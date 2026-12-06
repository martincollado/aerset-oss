# SPDX-License-Identifier: AGPL-3.0-or-later
"""The device attests before it is handed a credential: nonce, proof, and the receipt kept.

Revision ID: 0122
Revises: 0121

Carril **C1** of `docs/decisiones/acceso-movil-dossier.md` (issue #261), and the
column migration **0120 deliberately refused to add**. Its own header says so out
loud: «`attestation jsonb` **is deliberately NOT added** … it belongs to carril C
(App Attest / Play Integrity), which is blocked on a native build, and a column
nothing writes is a column whose shape is decided by whoever gets there first. C1
adds it in the migration that also writes it.» This is that migration.

## What the dossier measured, and what carriles A and B could not close

Carril A made a refused credential leave a line and stop being free to hammer;
carril B made the credential short-lived, rotating and revocable, and gave the
product the one thing it had never had — the ability to SEE a copy
(`app_rotate_extension_token`'s `reused` branch). None of that answers the
question §3.4 keeps returning to: **is the thing asking for a credential our app,
on a real device?** Anybody who can reach `POST /v1/link/exchange` can present a
link code, and §5.2 already ruled out the obvious human answer — «el segundo
factor correcto es la atestación del dispositivo, que no le pide nada al piloto».

So: Apple signs a certificate chain over a key that lives in the Secure Enclave
and over a nonce WE issued, and the server checks the chain before it mints
anything. The verifier is `aerset_domain/app_attest.py`; this file is the state
it needs.

## 1 · Three columns, and why the challenge is stored in PLAINTEXT

`attestation jsonb` is the receipt: platform, environment, key id, the attested
public key, Apple's own receipt and the app id it was checked against. It is
written on the PENDING row and survives redemption untouched, because 0120
redeems **in place** — the head keeps its id for ever, so the attestation of the
act that created a family stays attached to that family through every rotation.

`attest_challenge text` and `attest_challenge_expires_at timestamptz` are the
nonce, and they are the unusual half: **the challenge is stored as plaintext
while every other secret in this table is a sha256.** That is not an oversight
and it is not a relaxation:

- The server has to compute `SHA256(challenge)` to check the nonce Apple signed,
  so a hash of the challenge would make the check **impossible** rather than
  safer — there is nothing to compare a stored hash against.
- A challenge OPENS NOTHING. It is not presented anywhere, it authenticates
  nobody, and the only thing its holder can do with it is ask Apple to attest a
  Secure Enclave key against it — which is exactly what we are asking the phone
  to do. A leaked table of challenges is a leaked table of random strings.

They live on `extension_tokens` rather than in a table of their own for the
reason 0120 wrote when it weighed exactly this for `link_code_hash`: a table
would need its own RLS, its own policies, its own grants and a second
`SECURITY DEFINER` to be read with no tenant context — the whole 0060 apparatus,
to hold a value that lives five minutes.

## 2 · Three definers, and the ORDER they are called in is the security property

Both are `SECURITY DEFINER … SET search_path = ''`, `REVOKE`d from `PUBLIC` and
granted to the application role and nobody else, exactly like 0120's three: the
routes that use them answer with **no credential at all**, so `extension_tokens`'
RLS (0060) would otherwise return zero rows and no error — this repository's most
expensive shape of bug.

- **`app_issue_link_challenge`** writes the nonce on a pending row. It refuses
  the same four ways `app_redeem_link_code` does and with the same words, so the
  route above it can answer with ONE sentence whatever happened (§1.2).
- **`app_spend_link_challenge`** hands the nonce back and clears it in the same
  statement. It has to hand it back, because the check is CBOR, X.509 and an
  Apple root — none of which belongs in SQL. **The caller never SUPPLIES the
  challenge**: a nonce arriving from the thing being verified would turn the one
  check that ties this attestation to this link code into «does this attestation
  match the hash whoever sent it says it matches», i.e. no check at all.
- **`app_record_attestation`** writes the verified document, and it runs BEFORE
  `app_redeem_link_code`, in the same transaction. That order is what makes «a
  credential is never minted un-attested» structural instead of a promise: the
  mint does not happen until the bytes have verified.

**A failed verification is a ROLLBACK and that is the safe direction.** The route
raises, `deps.get_session` rolls back, the spent nonce comes back and the link
code is left unredeemed — nothing was granted. It is the OPPOSITE of the trap
carril B3 documents, where a rollback undid a **revocation** and left a copied
credential alive.

**`app_redeem_link_code` is NOT touched**, and that is deliberate. Widening its
signature would mean `DROP` + `CREATE` on a definer over the credentials table —
a window with no function and an ACL to put back (the price 0095 and 0097 paid) —
to buy nothing: the attestation is already on the row when redemption runs, and
redemption updates that same row without clearing it.

## 3 · What this migration does NOT do

- **It does not make attestation REQUIRED.** That is `APP_ATTEST_REQUIRED`, a
  ConfigMap key, false on a laptop (the simulator cannot attest at all) and true
  in stg and pro. A column is the wrong place for an operational switch.
- **It knows nothing about Android.** Play Integrity is out of C1 — there is no
  Google account for this product yet — and the seam is inside the `jsonb`: the
  document names its `platform`, so the day a Play Integrity verdict is verified
  it is a second value and a second verifier, and nothing that reads the column
  learns a new shape. A column per platform would have been the version of this
  that has to be migrated again.
- **It does not verify anything.** No CBOR, no X.509 and no Apple root in SQL.
  The verifier is a pure Python module with tests; a copy of it here would be a
  second implementation of a security check, in the language with the fewest
  ways to test it.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0122"
down_revision = "0121"
branch_labels = None
depends_on = None

_TABLE = "extension_tokens"
_APP_ROLE = "aerset_app"

#: The three columns. All nullable, and every `NULL` is a FACT rather than a gap:
#: a legacy `llx_`, an extension token and every phone linked before this wave
#: have no attestation and never will, and a row whose challenge is `NULL` is one
#: that has not been asked for a proof (or has already spent the one it was
#: given).
_COLUMNS = (
    f"ALTER TABLE {_TABLE} ADD COLUMN IF NOT EXISTS attestation jsonb",
    f"ALTER TABLE {_TABLE} ADD COLUMN IF NOT EXISTS attest_challenge text",
    f"ALTER TABLE {_TABLE} ADD COLUMN IF NOT EXISTS attest_challenge_expires_at timestamptz",
)

#: C1's first door. Writes the nonce on a PENDING row and says why when it will
#: not.
#:
#: The refusal vocabulary is `app_redeem_link_code`'s, word for word, on purpose:
#: the two routes refuse the same four situations and the LOG has to be able to
#: group them. It is plpgsql and not sql because the four reasons have to be told
#: apart before the `UPDATE`, which is the same shape 0120 wrote one door along.
#:
#: **It overwrites an existing challenge without complaint.** A phone that asked,
#: lost the answer and asked again is the ordinary case — a second challenge
#: invalidates the first by replacing it, which is what «one-time» has to mean
#: when the client may have to retry.
_ISSUE_CHALLENGE = """
CREATE FUNCTION app_issue_link_challenge(
    p_code_hash text,
    p_challenge text,
    p_ttl_s integer
)
RETURNS TABLE (refusal text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_id uuid;
    v_reason text;
BEGIN
    SELECT et.id,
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
      INTO v_id, v_reason
      FROM public.extension_tokens et
     WHERE et.link_code_hash = p_code_hash;

    IF NOT FOUND THEN
        RETURN QUERY SELECT 'invalid'::text;
        RETURN;
    END IF;
    IF v_reason IS NOT NULL THEN
        RETURN QUERY SELECT v_reason;
        RETURN;
    END IF;

    UPDATE public.extension_tokens et
       SET attest_challenge = p_challenge,
           attest_challenge_expires_at = now() + make_interval(secs => p_ttl_s),
           updated_at = now()
     WHERE et.id = v_id;

    RETURN QUERY SELECT NULL::text;
END
$$
"""
_ISSUE_CHALLENGE_SIGNATURE = "app_issue_link_challenge(text, text, integer)"

#: C1's second door. **Reads the nonce and SPENDS it in the same statement.**
#:
#: The verification cannot happen in SQL —it is CBOR, X.509 and an Apple root—
#: so the nonce has to come OUT of the database for `aerset_domain/app_attest.py`
#: to check what Apple signed against it. Handing it back and clearing it at once
#: is what makes it one-time **by construction** rather than by a clause somebody
#: has to remember, which is the argument 0120 used to reject overloading
#: `token_hash` with `token_version = 0`.
#:
#: `RETURNING` would give the NEW value (`NULL`), so the old one is read into a
#: variable first. That is also why this is plpgsql.
#:
#: **Spending it is safe to roll back and that is the point**: a verification
#: that fails raises, `deps.get_session` rolls the transaction back, the nonce
#: comes back and the phone can retry. It is the OPPOSITE direction from the trap
#: carril B3 documents, where a rollback undid a **revocation** and left a copied
#: credential alive: here a rollback un-does a grant that never happened.
#:
#: `no-challenge` is a fifth reason and it is NOT folded into `expired`: it means
#: this code was never asked for a proof, or the proof it was asked for has aged
#: out, and the way out of both is one more call to `POST /v1/link/challenge`,
#: which the app makes on its own. `expired` is about the link CODE and its way
#: out is a new QR on a computer. Two different acts, so two different words —
#: for the LOG. On the wire they are one sentence, like everything else here.
_SPEND_CHALLENGE = """
CREATE FUNCTION app_spend_link_challenge(p_code_hash text)
RETURNS TABLE (challenge text, refusal text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_id uuid;
    v_challenge text;
    v_expires timestamptz;
    v_reason text;
BEGIN
    SELECT et.id, et.attest_challenge, et.attest_challenge_expires_at,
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
      INTO v_id, v_challenge, v_expires, v_reason
      FROM public.extension_tokens et
     WHERE et.link_code_hash = p_code_hash;

    IF NOT FOUND THEN
        RETURN QUERY SELECT NULL::text, 'invalid'::text;
        RETURN;
    END IF;
    IF v_reason IS NOT NULL THEN
        RETURN QUERY SELECT NULL::text, v_reason;
        RETURN;
    END IF;
    IF v_challenge IS NULL OR v_expires IS NULL OR v_expires <= now() THEN
        RETURN QUERY SELECT NULL::text, 'no-challenge'::text;
        RETURN;
    END IF;

    UPDATE public.extension_tokens et
       SET attest_challenge = NULL,
           attest_challenge_expires_at = NULL,
           updated_at = now()
     WHERE et.id = v_id;

    RETURN QUERY SELECT v_challenge, NULL::text;
END
$$
"""
_SPEND_CHALLENGE_SIGNATURE = "app_spend_link_challenge(text)"

#: C1's third door. Writes the verified document on the row that is still
#: PENDING, so redemption —which runs next, in the same transaction— produces a
#: credential that already carries its receipt. A credential can therefore never
#: exist un-attested: the mint does not happen until the bytes have verified.
#:
#: It returns the row count, like `app_apply_subscription`, so a write that hit
#: nothing is a line in the log and not a 200 — and unlike the two doors above it
#: does **not** classify anything: by the time it runs, the code has already been
#: looked at twice in this same transaction and the only way it can match nothing
#: is a bug in the caller.
_RECORD_ATTESTATION = """
CREATE FUNCTION app_record_attestation(p_code_hash text, p_attestation jsonb)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_count integer;
BEGIN
    UPDATE public.extension_tokens et
       SET attestation = p_attestation,
           updated_at = now()
     WHERE et.link_code_hash = p_code_hash;
    GET DIAGNOSTICS v_count = ROW_COUNT;
    RETURN v_count;
END
$$
"""
_RECORD_ATTESTATION_SIGNATURE = "app_record_attestation(text, jsonb)"

_DEFINERS = (
    (_ISSUE_CHALLENGE, _ISSUE_CHALLENGE_SIGNATURE),
    (_SPEND_CHALLENGE, _SPEND_CHALLENGE_SIGNATURE),
    (_RECORD_ATTESTATION, _RECORD_ATTESTATION_SIGNATURE),
)


def _assert_the_definers_are_not_public(conn: sa.engine.Connection) -> None:
    """`EXECUTE` revoked from `PUBLIC`, granted to the application role.

    Read BACK rather than trusted, which is 0095's lesson and 0098's: a fresh
    function's default ACL is `EXECUTE` to `PUBLIC`, and on a definer over this
    table that is every credential in the product readable by whoever holds the
    application connection. A `REVOKE` that removes nothing is not an error in
    PostgreSQL, so the only honest check is the privilege itself.
    """
    for _, signature in _DEFINERS:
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


def _probe_the_attestation_doors(conn: sa.engine.Connection) -> None:
    """Four facts the columns alone do not state, measured against the real rows.

    **The probe writes as a TENANT** (`set_config('app.tenant_id', …)`), which is
    the house rule since 0107 and 0108 died in the PreSync hook: in the cluster
    the migration role is `NOSUPERUSER NOBYPASSRLS`, so a policy refuses the row
    before any `CHECK` sees it and the probe fails for the wrong reason. This
    table is `ENABLE` and not `FORCE` (0060, with its reason), so locally the
    owner never meets the policy — which is exactly why the context is set anyway
    rather than «measured» on a laptop that cannot measure it.

    Everything written here is rolled back.
    """
    tenant = "probe-0122"
    with conn.begin_nested() as probe:
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        conn.execute(
            sa.text(
                'INSERT INTO "user" (id, name, email) '
                "VALUES ('probe-0122-user', 'probe', 'probe-0122@example.invalid')"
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
                "VALUES ('probe-0122-member', :t, 'probe-0122-user', 'owner', now())"
            ),
            {"t": tenant},
        )

        def pending(code: str) -> None:
            conn.execute(
                sa.text(
                    f"INSERT INTO {_TABLE} "
                    "(tenant_id, user_id, token_hash, name, link_code_hash, "
                    " link_code_expires_at, created_at, updated_at) "
                    "VALUES (:t, 'probe-0122-user', NULL, 'probe', :c, "
                    "        now() + interval '10 minutes', now(), now())"
                ),
                {"t": tenant, "c": code},
            )

        # 1 · A code nobody minted gets `invalid` from BOTH classifying doors,
        # and neither of them says anything else. That is §1.2 at the level SQL
        # can hold it: the reason class exists for the log, and «this code never
        # existed» must not be a separate shape from «this code is spent».
        pending("1" * 64)
        for statement in (
            "SELECT refusal FROM app_issue_link_challenge(:c, 'llq_x', 300)",
            "SELECT refusal FROM app_spend_link_challenge(:c)",
        ):
            said = conn.execute(sa.text(statement), {"c": "f" * 64}).scalar_one()
            if said != "invalid":
                raise RuntimeError(
                    f"an unknown link code got {said!r} out of a C1 door instead of 'invalid': "
                    "the attestation doors have started to enumerate."
                )

        # 2 · A code with no challenge has nothing to verify against. This is the
        # property that stops a phone —or anybody— from handing us a proof made
        # for a nonce of its own choosing: there is no nonce until WE write one.
        said = conn.execute(
            sa.text("SELECT refusal FROM app_spend_link_challenge(:c)"), {"c": "1" * 64}
        ).scalar_one()
        if said != "no-challenge":
            raise RuntimeError(
                f"a code with no challenge was handed one anyway ({said!r}): the nonce "
                "stopped being something the SERVER issues."
            )

        # 3 · The nonce is ONE-TIME by construction. Issue, spend, spend again —
        # the second call must find nothing, or a captured attestation could be
        # replayed against the same code for as long as that code lives.
        refused = conn.execute(
            sa.text("SELECT refusal FROM app_issue_link_challenge(:c, :q, 300)"),
            {"c": "1" * 64, "q": "llq_probe"},
        ).scalar_one()
        if refused is not None:
            raise RuntimeError(f"a live pending code could not be given a challenge: {refused!r}")
        first = conn.execute(
            sa.text("SELECT challenge, refusal FROM app_spend_link_challenge(:c)"),
            {"c": "1" * 64},
        ).one()
        if first.refusal is not None or first.challenge != "llq_probe":
            raise RuntimeError(
                f"spending a live challenge answered {first!r}: the route would have no nonce "
                "to verify Apple's signature against."
            )
        second = conn.execute(
            sa.text("SELECT refusal FROM app_spend_link_challenge(:c)"), {"c": "1" * 64}
        ).scalar_one()
        if second != "no-challenge":
            raise RuntimeError(
                f"a spent challenge answered {second!r} and not 'no-challenge': the nonce is "
                "replayable, which is the ONE thing it exists to prevent."
            )

        # 4 · The attestation SURVIVES redemption, which is the whole reason it
        # is written on the pending row instead of after the fact. 0120 redeems
        # in place, so the receipt of the act that created a family stays with
        # that family through every rotation it will ever do.
        #
        # `CAST(:a AS jsonb)` and never `:a::jsonb`: SQLAlchemy's parameter
        # parser reads the second colon as another bind and the statement dies
        # with a syntax error — the trap `recording.py` documents for a `dict`
        # going into a `jsonb` through `text()`.
        written = conn.execute(
            sa.text("SELECT app_record_attestation(:c, CAST(:a AS jsonb))"),
            {"c": "1" * 64, "a": '{"platform": "apple-app-attest"}'},
        ).scalar_one()
        if written != 1:
            raise RuntimeError(
                f"recording an attestation touched {written} rows: the credential would be "
                "minted with no record of the device that proved itself."
            )
        redeemed = conn.execute(
            sa.text("SELECT id, refusal FROM app_redeem_link_code(:c, :a, :r, 300)"),
            {"c": "1" * 64, "a": "2" * 64, "r": "3" * 64},
        ).one()
        if redeemed.refusal is not None:
            raise RuntimeError(f"an attested code could not be redeemed: {redeemed.refusal!r}")
        kept = conn.execute(
            sa.text(f"SELECT attestation->>'platform' FROM {_TABLE} WHERE id = :i"),
            {"i": redeemed.id},
        ).scalar_one()
        if kept != "apple-app-attest":
            raise RuntimeError(
                f"redemption lost the attestation ({kept!r}): the credential would carry no "
                "record of the device that proved itself."
            )

        probe.rollback()


def upgrade() -> None:
    conn = op.get_bind()

    for statement in _COLUMNS:
        op.execute(statement)
    for body, signature in _DEFINERS:
        op.execute(body)
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO {_APP_ROLE}")

    _assert_the_definers_are_not_public(conn)
    _probe_the_attestation_doors(conn)

    # What this migration is walking into, as numbers rather than as a promise.
    # Everything is expected to be zero on the day it lands — nothing has ever
    # attested — and that zero is the point: it is the baseline against which
    # «how many phones have proved themselves» becomes a question with an answer.
    total, alive, rotating, attested = conn.execute(
        sa.text(
            f"SELECT count(*), "
            f"       count(*) FILTER (WHERE revoked_at IS NULL), "
            f"       count(*) FILTER (WHERE revoked_at IS NULL AND refresh_hash IS NOT NULL), "
            f"       count(*) FILTER (WHERE attestation IS NOT NULL) "
            f"FROM {_TABLE}"
        )
    ).one()
    print(
        f"0122 · device credentials: {total} · alive: {alive} · rotating families: {rotating} · "
        f"attested: {attested} (expected 0 on the day this lands) · "
        "APP_ATTEST_REQUIRED is a ConfigMap key and NOT a column: false on a laptop, "
        "true in stg and pro. Play Integrity (Android) is out of C1 and its seam is "
        "the `platform` field inside the jsonb."
    )


def downgrade() -> None:
    for _, signature in _DEFINERS:
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")
    # The three columns go together and the attestations go with them. That is
    # the honest way back and it is said here rather than discovered: an
    # attestation is a RECEIPT of a check that happened, so keeping the column
    # while removing the doors that write it would leave a product claiming to
    # record something nothing can record. Whoever needs the receipts back
    # re-links the phones, which is one QR each.
    for column in ("attest_challenge_expires_at", "attest_challenge", "attestation"):
        op.execute(f"ALTER TABLE {_TABLE} DROP COLUMN IF EXISTS {column}")
