# SPDX-License-Identifier: AGPL-3.0-or-later
"""One attested key, one credential — and the door that lets the rotation be CHECKED first.

Revision ID: 0124
Revises: 0123

The two findings carril **C2** wrote down in wave 77 instead of forgetting them,
both of them in `docs/decisiones/acceso-movil-dossier.md` («Lo que queda abierto,
con nombre») and both of them a migration by construction: an index and a door.

## 1 · The attested public key is unique on this PLATFORM

Apple's own sentence, from *Validating apps that connect to your server*: «As an
added protection against replay attacks, make sure that the public key doesn't
already have an association with another user.» Until today two rows of
`extension_tokens` could carry the same one, because nothing said they could not:
C1 verified an attestation object against a nonce of ours and wrote the receipt,
and a receipt is not a constraint.

**What is indexed is `attestation->>'key_id'`, and that IS the public key.** Apple
defines the key identifier as the SHA-256 of the attested public key — the check
`app_attest.py` implements as «the **key identifier** — `SHA256` of the leaf's
uncompressed P-256 point — equals the `key_id` the client sent» (check 4 of the
seven, Apple's own order). So «two rows with the same key id» and «two rows with
the same public key» are the same statement, and the key id is the cheaper half of
it: 44 characters of base64 against ~120 of DER, and it is the value Apple's
recommendation is phrased about.

**An EXPRESSION index and not a generated column**, measured rather than
preferred:

- a `GENERATED ALWAYS AS (attestation->>'key_id') STORED` column rewrites the
  credentials table — the one table every phone and every extension in the field
  authenticates against — to hold a value that is already in the row;
- PostgreSQL 18's cheap generated columns are the VIRTUAL ones, and a virtual
  generated column **cannot be indexed**, so the cheap half does not buy the
  thing this migration needs;
- and a column would be a column **per platform**. 0122 chose the `jsonb` exactly
  so that the day a Play Integrity verdict is verified it is one more value and
  one more verifier, with nothing that reads the column learning a new shape. A
  `key_id` column is Apple's vocabulary in the schema, which is the version of
  this that has to be migrated again.

**It is PARTIAL on «there is a key id» and that is what makes it deployable**:
every legacy `llx_`, every browser extension, every phone linked before the first
native build and every tombstone 0120 writes carries `attestation IS NULL`, so
none of them is in the index and none of them can collide with another. A document
that carries no `key_id` member —a Play Integrity receipt, one day— is also out,
because `->>` answers `NULL` for a member that is not there: that is a second,
quieter property and the probe below pins it, since an index that folded every
key-less document onto one row would refuse the SECOND Android handset ever to
attest.

**It covers REVOKED rows too, and that is the deliberate half.** The honest device
never meets it: `@expo/app-integrity`'s `generateKeyAsync` mints a **fresh key per
link** (Apple attests a key exactly once), so a phone that re-links — after
`clearCredential`, a reinstall, a restore — presents a key id that has never
existed before. The only body that can carry an already-bound key id is a COPIED
attestation object being replayed against a second link code, which is precisely
what Apple's sentence is about, and excluding revoked rows would let that copy be
re-bound the moment somebody unlinked the original. What the index does cost is
that the binding lasts as long as the ROW: the worker's purge takes revoked rows
away at `EXTENSION_TOKEN_PURGE_DAYS`, and a key id goes with them. Said out loud
rather than implied — it is a purge and not a decision.

**The route's half is in `routes/link.py::_attest_or_refuse`**, and it is the index
that detects the clash rather than a `SELECT` in front of it: a prior read would be
a race —two link codes attesting with one copied object in the same instant— and
this is the one place in the flow where two callers can be fighting over the same
value. The refusal is `device_attest.key_bound`, 403 like the rest of the
`device_attest` family, with words in both languages.

## 2 · The check BEFORE the rotation: `app_peek_extension_token_family`

C2 had to rotate first and verify afterwards, and wrote down why: «la única forma
de saber a qué fila pertenece un refresh token es preguntarle a la definidora, y
la definidora **rota**». It bought the property back with atomicity — the
rotation and the revocation in one transaction — and named the improvement for
this wave. This is that door.

**The two candidates, measured.**

- **Widening `app_rotate_extension_token` to return `attestation`** is `DROP` +
  `CREATE` + `REVOKE`/`GRANT` on the definer that rotates every credential in the
  field (0118's trap, and the price 0095 and 0097 paid), i.e. a window with no
  function in it on the hot path of every handset — and it does **not** deliver
  the order. The statement that identifies the row is still the statement that
  rotates it; the caller would learn the attestation at the same instant the
  rotation had already happened, which is exactly where C2 already is. It buys one
  fewer round trip and nothing else.
- **A peek** does deliver it: the row is identified by a door that writes nothing,
  the signature is verified against the document it returns, and only then is the
  rotation performed. It also touches nothing that exists — 0122's argument for
  not widening `app_redeem_link_code`, word for word.

And the round trip it seems to add is not one. Today a rotation on an attested
family runs four statements: rotate, `set_config`, the `SELECT` of the attestation
under RLS, and the counter `UPDATE`. With the peek it runs four: peek,
`set_config`, the counter `UPDATE`, rotate. An UNATTESTED family — every phone in
the field — runs **two** instead of three, because the peek's answer already says
there is nothing to check and the RLS `SELECT` disappears. The peek is not the
price of the honest order; it is the same price.

**Why its answer can be trusted to name the same row the rotation will rotate**:
`refresh_hash` is UNIQUE across the whole table (0120, and for this reason) so
there is exactly one row it can be, and `revoked_at IS NULL AND replaced_by IS
NULL` is 0120's own definition of «this row is the live head».

**It is not an ORACLE, which is B3's rule and the reason it returns so little.**

- **No side effect.** No `last_used_at`, no rotation, no `token_version`. It is
  `LANGUAGE sql STABLE`, so the catalogue itself says it cannot write
  (`pg_proc.provolatile = 's'`, read back below) — and a definer that could write
  would be a second place where a rotation can happen.
- **Nothing for a revoked family and nothing for a tombstone.** A refresh that has
  already been spent is the replay showing itself, and the peek must not hand its
  document to whoever presents it: that branch has to reach
  `app_rotate_extension_token`, which is the only thing in this product that
  classifies `reused` and revokes the family for it.
- **It classifies NOTHING.** No membership `EXISTS`, no idle window, no expiry —
  those are the five reasons 0120's door computes and it stays the only one that
  does. A peek that refused for a reason of its own would be a second answer to
  «is this credential good», and the ROUTE's answer would then depend on which of
  the two it read.
- **Its answer never reaches the wire.** `POST /v1/auth/refresh` refuses with one
  sentence whatever happened (§1.2), and the rate limit in front of it is carril
  A2's `FAILED_BEARER_*`, unchanged: the peek adds no bucket because it adds no
  attempt.

Nothing in it reads a `FORCE` table (`extension_tokens` is `ENABLE`, 0060 with its
reason), so it stays out of the sweep of `test_definer_under_force.py` instead of
turning a switch on — which is the right side of that test to be on.

## 3 · What this migration does NOT do

- **It does not de-duplicate anything.** If the scan below finds two credentials
  sharing an attested key it ABORTS and names them, because choosing which of two
  families is the real phone is a decision somebody makes with the studio's list
  in front of them — and the wrong choice logs a pilot out in a field. On the day
  this lands the count is expected to be **zero**: `APP_ATTEST_REQUIRED` is
  `false` in both overlays, so nothing has ever attested (0122 printed
  `attested: 0` and that is still the baseline).
- **It does not touch `app_rotate_extension_token`, `app_use_extension_token` or
  any of 0122's three.** Not one `DROP` on a definer over the credentials table.
- **It does not make the assertion required anywhere.** That is still
  `APP_ATTEST_REQUIRED`, a ConfigMap key, and still `false` in stg and pro until
  the checklist in `CLAUDE.md` is met.

Create Date: 2026-09-12
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0124"
down_revision = "0123"
branch_labels = None
depends_on = None

_TABLE = "extension_tokens"
_APP_ROLE = "aerset_app"
_INDEX = f"uq_{_TABLE}_attest_key_id"

#: Apple's key identifier is the SHA-256 of the attested public key, so this is
#: the public key's identity and not a nickname for it. Partial on «there is one»:
#: see the header for the four populations that are deliberately outside.
_UNIQUE_KEY = (
    f"CREATE UNIQUE INDEX {_INDEX} ON {_TABLE} ((attestation->>'key_id')) "
    "WHERE attestation->>'key_id' IS NOT NULL"
)

#: The door that lets `routes/link.py::refresh` check the signature BEFORE it
#: rotates. Everything it does not do is the point; the header lists it.
#:
#: `revoked_at IS NULL AND replaced_by IS NULL` is one fact written twice on
#: purpose — a tombstone is revoked from birth, so either clause alone would keep
#: it out — because the row that must never be peeked is exactly the tombstone:
#: it is the row a replayed refresh token matches, and its branch belongs to
#: `app_rotate_extension_token`, the only function that answers `reused`.
_PEEK = """
CREATE FUNCTION app_peek_extension_token_family(p_refresh_hash text)
RETURNS TABLE (id uuid, tenant_id text, attestation jsonb)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT et.id, et.tenant_id, et.attestation
      FROM public.extension_tokens et
     WHERE et.refresh_hash = p_refresh_hash
       AND et.revoked_at IS NULL
       AND et.replaced_by IS NULL
$$
"""
_PEEK_SIGNATURE = "app_peek_extension_token_family(text)"


def _assert_the_peek_answers_three_columns(conn: sa.engine.Connection) -> None:
    """`id`, `tenant_id` and `attestation`, by NAME.

    `routes/link.py` selects the three by name, so a shape that drifted would be a
    `SELECT` of a column that is not there — i.e. every phone in the field unable
    to rotate five minutes after this deploys. Checked rather than trusted for
    0120's reason: the failure is silent in the worst direction.
    """
    columns = (
        conn.execute(
            sa.text(
                "SELECT pg_get_function_result(p.oid) FROM pg_proc p "
                "JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = 'public' "
                "AND p.proname = 'app_peek_extension_token_family'"
            )
        )
        .scalar_one()
        .lower()
    )
    for name in ("id uuid", "tenant_id text", "attestation jsonb"):
        if name not in columns:
            raise RuntimeError(
                f"app_peek_extension_token_family does not return `{name}`: it answers "
                f"{columns}. `POST /v1/auth/refresh` would raise on every request."
            )


def _assert_the_peek_cannot_WRITE(conn: sa.engine.Connection) -> None:
    """`provolatile = 's'`, read out of the catalogue.

    The whole value of a peek is that it has no side effect, and «no side effect»
    is a claim about a body that somebody will edit one day. `STABLE` is the
    catalogue holding that claim: PostgreSQL refuses to EXECUTE an
    `INSERT`/`UPDATE`/`DELETE` inside a function declared non-volatile («INSERT is
    not allowed in a non-volatile function»), so a write added to this body is a
    rotation that RAISES on the first call rather than the refresh path quietly
    gaining a second writer.
    """
    # `provolatile` is a `"char"`, which asyncpg hands back as a single BYTE
    # (`b"s"`) rather than a string — measured, and it is why this reads the
    # catalogue through a cast instead of comparing the raw value: a comparison
    # against "s" is false for `b"s"`, so the check would abort every deploy while
    # the function was perfectly declared.
    volatility = conn.execute(
        sa.text(
            "SELECT p.provolatile::text FROM pg_proc p "
            "JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname = 'public' AND p.proname = 'app_peek_extension_token_family'"
        )
    ).scalar_one()
    if volatility != "s":
        raise RuntimeError(
            f"app_peek_extension_token_family is declared {volatility!r} and not 's' (STABLE): "
            "a door that identifies a credential without rotating it has to be unable to write."
        )


def _assert_the_definer_is_not_public(conn: sa.engine.Connection) -> None:
    """`EXECUTE` revoked from `PUBLIC` and granted to the application role.

    0095's lesson and 0098's, read back rather than trusted: a fresh function's
    default ACL is `EXECUTE` to `PUBLIC`, and on a definer over this table that is
    «which row does this refresh token belong to» answerable by anybody holding any
    connection to this database.
    """
    for role, expected in (("public", False), (_APP_ROLE, True)):
        has = conn.execute(
            sa.text("SELECT has_function_privilege(:r, :f, 'EXECUTE')"),
            {"r": role, "f": _PEEK_SIGNATURE},
        ).scalar()
        if has is not expected:
            raise RuntimeError(
                f"EXECUTE on {_PEEK_SIGNATURE} for {role} is {has}, expected {expected}: "
                "a definer over the credentials table is open, or the API cannot call it."
            )
    acl = conn.execute(
        sa.text(
            "SELECT coalesce(p.proacl::text, '<default: PUBLIC>') FROM pg_proc p "
            "JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname = 'public' AND p.proname = 'app_peek_extension_token_family'"
        )
    ).scalar_one()
    # The `proacl` itself, like `test_definer_under_force.py` reads it for
    # `app_tenant_by_domain`: `has_function_privilege` answers the QUESTION, this
    # answers what is written down, and the two disagreeing is what 0063 found.
    if "PUBLIC" in acl or f"{_APP_ROLE}=X" not in acl:
        raise RuntimeError(
            f"the ACL of {_PEEK_SIGNATURE} reads {acl}: it must name the application role "
            "and never PUBLIC."
        )


def _refuse_the_duplicates(conn: sa.engine.Connection) -> None:
    """The scan that runs BEFORE the index, so the abort names the rows.

    A `CREATE UNIQUE INDEX` that fails says «could not create unique index» and a
    key value; it does not say whose credentials they are, and that is the only
    thing the person reading the hook's output needs. So the duplicates are looked
    for first and the migration refuses by NAME.

    **It does not fix them**, and the header says why: deciding which of two
    families is the real phone is somebody's decision, and getting it wrong logs a
    pilot out in a field. Zero is the expected answer on the day this lands.
    """
    rows = conn.execute(
        sa.text(
            f"SELECT attestation->>'key_id' AS key_id, count(*) AS families, "
            f"       string_agg(id::text, ', ' ORDER BY created_at) AS ids "
            f"  FROM {_TABLE} "
            f" WHERE attestation->>'key_id' IS NOT NULL "
            f" GROUP BY 1 HAVING count(*) > 1 "
            f" ORDER BY 2 DESC, 1"
        )
    ).all()
    if rows:
        # Eight characters of the key id and never the whole one, the discipline
        # `_fingerprint` keeps for a token hash. A key id is public —it is the
        # SHA-256 of a public key— but the row ids are what the studio's list is
        # read by, and they are what somebody has to act on.
        named = "; ".join(
            f"key {row.key_id[:8]}… shared by {row.families} rows: {row.ids}" for row in rows
        )
        raise RuntimeError(
            f"0124 · {len(rows)} attested public keys are bound to more than one credential, "
            f"so the unique index cannot be created: {named}. Apple's rule is that a public key "
            "must not already have an association with another user, and a duplicate is either a "
            "copied attestation object or a bug in the exchange. Decide in the studio's list which "
            "family is the phone, revoke the others (`DELETE /v1/extension-tokens/{id}`), and run "
            "this migration again. NOTHING is fixed automatically on purpose: the wrong choice "
            "logs a pilot out in a field."
        )


def _probe_the_index_and_the_peek(conn: sa.engine.Connection) -> None:
    """Six facts neither the index nor the function body states on its own.

    **The probe writes as a TENANT** (`set_config('app.tenant_id', …)`), which is
    the house rule since 0107 and 0108 died in the PreSync hook: in the cluster
    the migration role is `NOSUPERUSER NOBYPASSRLS`, so a policy refuses the row
    before any `CHECK` or index sees it and the probe fails for the wrong reason.
    This table is `ENABLE` and not `FORCE` (0060, with its reason), so locally the
    owner never meets the policy — which is exactly why the context is set anyway
    rather than «measured» on a laptop that cannot measure it.

    Everything written here is rolled back.
    """
    tenant = "probe-0124"
    key = "probe-0124-key-id"
    with conn.begin_nested() as probe:
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        conn.execute(
            sa.text(
                'INSERT INTO "user" (id, name, email) '
                "VALUES ('probe-0124-user', 'probe', 'probe-0124@example.invalid')"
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
                "VALUES ('probe-0124-member', :t, 'probe-0124-user', 'owner', now())"
            ),
            {"t": tenant},
        )

        def attested(access: str, refresh: str, document: str | None) -> str:
            """A live head, with or without a receipt on it.

            `CAST(:d AS jsonb)` and never `:d::jsonb`: SQLAlchemy's parameter
            parser reads the second colon as another bind and the statement dies
            with a syntax error — the trap `recording.py` documents.
            """
            return conn.execute(
                sa.text(
                    f"INSERT INTO {_TABLE} "
                    "(tenant_id, user_id, token_hash, name, refresh_hash, expires_at, "
                    " family_id, token_version, attestation, created_at, updated_at) "
                    "VALUES (:t, 'probe-0124-user', :a, 'probe', :r, "
                    "        now() + interval '5 minutes', NULL, 1, CAST(:d AS jsonb), "
                    "        now(), now()) RETURNING id"
                ),
                {"t": tenant, "a": access, "r": refresh, "d": document},
            ).scalar_one()

        head = attested(
            "a" * 64, "b" * 64, f'{{"platform": "apple-app-attest", "key_id": "{key}"}}'
        )
        conn.execute(sa.text(f"UPDATE {_TABLE} SET family_id = id WHERE id = :i"), {"i": head})

        # 1 · A SECOND credential carrying the same attested key is refused by the
        # database, which is the whole of finding 1. It is the index and not a
        # prior `SELECT` because two link codes can be attesting with one copied
        # object in the same instant, and only the index is atomic about that.
        try:
            with conn.begin_nested():
                attested(
                    "c" * 64, "d" * 64, f'{{"platform": "apple-app-attest", "key_id": "{key}"}}'
                )
        except sa.exc.IntegrityError as exc:
            if _INDEX not in str(exc):
                raise RuntimeError(
                    f"a duplicate attested key was refused by something else: {str(exc)[:200]}"
                ) from exc
        except sa.exc.ProgrammingError as exc:
            # The trap of 0107 and 0108: in the cluster the POLICY answers before
            # the index does, and then this probe would be measuring RLS.
            raise RuntimeError(
                f"the duplicate probe never reached the index: {str(exc)[:200]}. If it names "
                "row-level security, the probe's tenant context is not the row's tenant."
            ) from exc
        else:
            raise RuntimeError(
                "a second credential took an attested key that was already bound: Apple's «make "
                "sure that the public key doesn't already have an association with another user» "
                "is not enforced, which is the finding this migration exists to close."
            )

        # 2 · Another tenant is not a way round it. «Another user» is Apple's own
        # word, so the index is on the PLATFORM and not per studio — a copied
        # attestation replayed into a second studio is the case the rule is for.
        conn.execute(
            sa.text(
                'INSERT INTO organization (id, name, slug, "createdAt") '
                "VALUES ('probe-0124-b', 'b', 'probe-0124-b', now())"
            )
        )
        conn.execute(
            sa.text(
                'INSERT INTO "member" (id, "organizationId", "userId", role, "createdAt") '
                "VALUES ('probe-0124-member-b', 'probe-0124-b', 'probe-0124-user', 'owner', now())"
            )
        )
        conn.execute(sa.text("SELECT set_config('app.tenant_id', 'probe-0124-b', true)"))
        try:
            with conn.begin_nested():
                conn.execute(
                    sa.text(
                        f"INSERT INTO {_TABLE} "
                        "(tenant_id, user_id, token_hash, name, refresh_hash, attestation, "
                        " created_at, updated_at) "
                        "VALUES ('probe-0124-b', 'probe-0124-user', :a, 'probe', :r, "
                        "        CAST(:d AS jsonb), now(), now())"
                    ),
                    {
                        "a": "e" * 64,
                        "r": "f" * 64,
                        "d": f'{{"platform": "apple-app-attest", "key_id": "{key}"}}',
                    },
                )
        except sa.exc.IntegrityError:
            pass
        except sa.exc.ProgrammingError as exc:
            raise RuntimeError(
                f"the cross-tenant duplicate probe never reached the index: {str(exc)[:200]}"
            ) from exc
        else:
            raise RuntimeError(
                "a second STUDIO took an attested key that was already bound: the index is "
                "per tenant, and Apple's rule is about another USER."
            )
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})

        # 3 · The partial half, in both of its populations. Two rows with NO
        # attestation and two rows with a document that carries no `key_id` have
        # to coexist: the first is every credential in the field, the second is
        # the Play Integrity seam of 0122, and an index that folded either onto
        # one row would refuse the second phone ever to link.
        attested("1" * 64, "2" * 64, None)
        attested("3" * 64, "4" * 64, None)
        attested("5" * 64, "6" * 64, '{"platform": "play-integrity"}')
        attested("7" * 64, "8" * 64, '{"platform": "play-integrity"}')

        # 4 · A rotation on an ATTESTED family still works, which is the one way
        # this index could have broken every phone that ever attests: 0120's
        # tombstone does NOT copy `attestation`, so it takes no key id with it. If
        # somebody ever makes the receipt travel to the receipt, this is the line
        # that goes red instead of production.
        refused = conn.execute(
            sa.text("SELECT refusal FROM app_rotate_extension_token(:r, :a, :nr, 300, 90)"),
            {"r": "b" * 64, "a": "9" * 64, "nr": "0" * 64},
        ).scalar_one()
        if refused is not None:
            raise RuntimeError(
                f"an attested family could not rotate with the unique index in place: {refused!r}. "
                "If the tombstone has started to carry the attestation, every attested phone in "
                "the field stops rotating five minutes after this deploys."
            )
        ghost = conn.execute(
            sa.text(
                f"SELECT count(*) FROM {_TABLE}  WHERE replaced_by = :i AND attestation IS NOT NULL"
            ),
            {"i": head},
        ).scalar_one()
        if ghost:
            raise RuntimeError(
                "a tombstone came out carrying an attestation: the receipt of one act now exists "
                "twice, and the unique index is the thing that will notice next."
            )

        # 5 · The peek answers for the live head —with its tenant and its
        # document, which is what the route verifies against— and writes NOTHING.
        before = conn.execute(
            sa.text(f"SELECT last_used_at, updated_at, token_version FROM {_TABLE} WHERE id = :i"),
            {"i": head},
        ).one()
        seen = conn.execute(
            sa.text(
                "SELECT id, tenant_id, attestation->>'key_id' AS key_id "
                "  FROM app_peek_extension_token_family(:r)"
            ),
            {"r": "0" * 64},
        ).one_or_none()
        if seen is None or seen.id != head or seen.tenant_id != tenant or seen.key_id != key:
            raise RuntimeError(
                f"the peek did not name the live head of a rotated family: {seen!r}. The route "
                "would read no attestation and an attested family would rotate unsigned."
            )
        after = conn.execute(
            sa.text(f"SELECT last_used_at, updated_at, token_version FROM {_TABLE} WHERE id = :i"),
            {"i": head},
        ).one()
        if tuple(after) != tuple(before):
            raise RuntimeError(
                f"the peek changed the row: {tuple(before)} → {tuple(after)}. A door that "
                "identifies a credential must not be a second way to spend one."
            )

        # 6 · Nothing for a TOMBSTONE and nothing for a REVOKED family, which is
        # B3's rule: a spent refresh token is the replay showing itself and its
        # branch belongs to `app_rotate_extension_token`, the only function that
        # says `reused` and revokes the family for it.
        spent = conn.execute(
            sa.text("SELECT count(*) FROM app_peek_extension_token_family(:r)"),
            {"r": "b" * 64},
        ).scalar_one()
        if spent != 0:
            raise RuntimeError(
                "the peek answered for a SPENT refresh token: a replay would be handed the "
                "family's attestation and would never reach the door that revokes it."
            )
        conn.execute(sa.text(f"UPDATE {_TABLE} SET revoked_at = now() WHERE id = :i"), {"i": head})
        dead = conn.execute(
            sa.text("SELECT count(*) FROM app_peek_extension_token_family(:r)"),
            {"r": "0" * 64},
        ).scalar_one()
        if dead != 0:
            raise RuntimeError(
                "the peek answered for a REVOKED family: it has become an oracle that says "
                "«this credential existed» about a credential somebody revoked."
            )
        unknown = conn.execute(
            sa.text("SELECT count(*) FROM app_peek_extension_token_family(:r)"),
            {"r": "z" * 64},
        ).scalar_one()
        if unknown != 0:
            raise RuntimeError("the peek answered for a refresh token that does not exist.")

        probe.rollback()


def upgrade() -> None:
    conn = op.get_bind()

    _refuse_the_duplicates(conn)
    op.execute(_UNIQUE_KEY)

    op.execute(_PEEK)
    op.execute(f"REVOKE ALL ON FUNCTION {_PEEK_SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {_PEEK_SIGNATURE} TO {_APP_ROLE}")

    _assert_the_peek_answers_three_columns(conn)
    _assert_the_peek_cannot_WRITE(conn)
    _assert_the_definer_is_not_public(conn)
    _probe_the_index_and_the_peek(conn)

    # What this migration walked into, as numbers rather than as a promise. On the
    # day it lands every attested figure is expected to be ZERO —
    # `APP_ATTEST_REQUIRED` is false in both overlays, so no device has ever
    # proved itself — and that zero is the point: it is why a unique index can be
    # added to this table without a single conversation about whose phone loses.
    total, alive, attested_rows, keys = conn.execute(
        sa.text(
            f"SELECT count(*), "
            f"       count(*) FILTER (WHERE revoked_at IS NULL), "
            f"       count(*) FILTER (WHERE attestation IS NOT NULL), "
            f"       count(DISTINCT attestation->>'key_id') "
            f"FROM {_TABLE}"
        )
    ).one()
    print(
        f"0124 · device credentials: {total} · alive: {alive} · attested: {attested_rows} · "
        f"distinct attested keys: {keys} · duplicate keys found: 0 (a duplicate ABORTS this "
        "migration and names the rows; nothing is de-duplicated automatically) · "
        "the assertion is verified BEFORE the rotation from now on, through "
        "app_peek_extension_token_family (STABLE, no side effect, nothing for a revoked family)."
    )


def downgrade() -> None:
    # The route goes back to C2's order —rotate, then verify, in one transaction—
    # which is the shape wave 77 shipped and argued for. Nothing is lost but the
    # ordering property, and the atomicity that stood in for it is still there.
    op.execute(f"DROP FUNCTION IF EXISTS {_PEEK_SIGNATURE}")
    # And two credentials may carry one attested key again. Said out loud: this is
    # the direction Apple's recommendation warns about, and the only honest way
    # back — an index cannot be kept without the door that refuses politely in
    # front of it.
    op.execute(f"DROP INDEX IF EXISTS {_INDEX}")
