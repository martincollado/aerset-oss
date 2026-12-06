# SPDX-License-Identifier: AGPL-3.0-or-later
"""A review link that is not spent: the App Review demo credential.

## Why

App Review signs in with an old-shape link, `aerset://link?token=llx_…`. The app
proves it once and then calls `POST /v1/auth/upgrade`, which trades that `llx_` for
a rotating pair **by rewriting the row in place** (0120, rule (b) of B5). So the
link in the review notes works for exactly ONE reviewer: the second one, or a
resubmission, finds a credential whose `token_hash` is now an `lla_` that expired
five minutes after the first reviewer linked. The link in the notes is dead the
moment it is used.

## What this adds

Two columns, one `CHECK`, one trigger and a narrowing of two privileges.

- **`review_demo boolean NOT NULL DEFAULT false`.** A row marked like this is
  redeemed by `upgrade` WITHOUT being spent: every redemption INSERTS a new family
  (a new head, with its own pair) and the demo row is left exactly as it was. The
  `llx_` goes on answering, so every reviewer who pastes the link gets a phone of
  their own. It is a column and not a name convention or a prefix because it has
  to be something the database can refuse to let the application write.
- **`born_from uuid REFERENCES extension_tokens(id) ON DELETE CASCADE`.** The
  family a demo gave birth to points back at it. That is what the studio's list
  shows («nacida del enlace de revisión»), what the cap on live families counts,
  and what the cascade below walks. `CASCADE` and not `SET NULL`: a family lives
  while the demo that bore it lives, so a demo that is purged (the worker deletes
  what has been revoked for `EXTENSION_TOKEN_PURGE_DAYS`) takes its already
  revoked families with it in the same statement. Partial index on it, because
  every row that is NOT born from a demo — all of them today — has nothing to
  index.
- **`ck_extension_tokens_review_demo_is_legacy`, VALIDATED.** A demo is a legacy
  row and stays one for its whole life: `token_hash` set, and no `refresh_hash`,
  no `family_id`, no `expires_at`, no `link_code_hash`, no `replaced_by`, no
  `born_from`. That is the structural half of «a demo is never spent»: if any
  path ever tried the in-place upgrade on it (the route's branch is the front
  door; this is the backstop), the `UPDATE` fails with this constraint's name
  instead of silently consuming the link. Every existing row has `review_demo =
  false`, so validation cannot fail on the data that is there.
- **`app_revoke_review_demo_families()`, an AFTER UPDATE trigger.** Revoking a
  demo revokes every family born from it, in the same statement. **A trigger and
  not a line in a route, because there are FOUR ways a row gets `revoked_at` and
  only one of them is a route**: `DELETE /v1/extension-tokens/{id}` from the
  studio (application role, under RLS), `app_revoke_extension_family` (a definer,
  as the owner), the worker's idle sweep (owner) and the operator's script
  (owner). Code in the route would cover one of the four; the trigger covers all
  of them and nobody has to remember it. It is SECURITY INVOKER on purpose: under
  the application role the UPDATE it makes runs under the same tenant policy as
  the one that fired it, and a demo's families always share its tenant (the route
  copies it from the demo row it just read under RLS). It does not recurse: the
  `WHEN` asks for `NEW.review_demo`, and a family never is one (the `CHECK`).
- **The application can neither write `review_demo` nor move `born_from`.** A
  column-scoped `REVOKE` on a column is a no-op while the table-scoped privilege
  stands — 0029's lesson, repeated in 0117 — so the table privilege becomes a
  column privilege: `INSERT` on every column but `review_demo`, `UPDATE` on every
  column but `review_demo` and `born_from`. The list is READ from the catalogue
  and not typed, so no column that exists today loses a privilege it had; and it
  is READ BACK afterwards, because a privilege that also arrives through `PUBLIC`
  or a role membership makes the `REVOKE` succeed and change nothing. The price
  is written down: **a column added to this table from now on has to be granted
  explicitly**, and `test_review_demo_credential.py` fails naming it if it is not.
  Minting a demo is the owner's act (`python -m aerset_api.scripts.review_demo`),
  never a route open to any member.

## What it does NOT touch

No definer changes. `app_use_extension_token` already answers a demo exactly like
any `llx_` (it is one), `app_rotate_extension_token` never matches it (a demo has
no `refresh_hash`), and `app_revoke_extension_family` needs nothing new because the
trigger fires under it. `extension_tokens` stays `ENABLE` and not `FORCE` (0060),
so the three owner paths above bypass RLS and the trap of a definer reading a
FORCE table does not arise.

Revision ID: 0148
Revises: 0147
Create Date: 2026-09-30
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0148"
down_revision = "0147"
branch_labels = None
depends_on = None

_APP_ROLE = "aerset_app"

#: The two columns the application must never write. `review_demo` in neither
#: verb; `born_from` is INSERTED by `POST /v1/auth/upgrade` (the family it writes
#: points at the demo it came from) and never moved afterwards.
_NOT_INSERTED = frozenset({"review_demo"})
_NOT_UPDATED = frozenset({"review_demo", "born_from"})

_CHECK = """
ALTER TABLE extension_tokens
  ADD CONSTRAINT ck_extension_tokens_review_demo_is_legacy CHECK (
    NOT review_demo
    OR (
      token_hash IS NOT NULL
      AND refresh_hash IS NULL
      AND family_id IS NULL
      AND expires_at IS NULL
      AND link_code_hash IS NULL
      AND replaced_by IS NULL
      AND born_from IS NULL
    )
  )
"""

_TRIGGER_FUNCTION = """
CREATE FUNCTION app_revoke_review_demo_families()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    UPDATE public.extension_tokens et
       SET revoked_at = NEW.revoked_at, updated_at = now()
     WHERE et.born_from = NEW.id
       AND et.revoked_at IS NULL;
    RETURN NULL;
END
$$
"""

_TRIGGER = """
CREATE TRIGGER extension_tokens_review_demo_cascade
AFTER UPDATE OF revoked_at ON extension_tokens
FOR EACH ROW
WHEN (NEW.review_demo AND OLD.revoked_at IS NULL AND NEW.revoked_at IS NOT NULL)
EXECUTE FUNCTION app_revoke_review_demo_families()
"""


def _columns(bind) -> list[str]:
    return list(
        bind.execute(
            sa.text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'extension_tokens' "
                "ORDER BY ordinal_position"
            )
        ).scalars()
    )


def _read_back(bind) -> None:
    """The privileges as PostgreSQL resolves them, not as this file wrote them."""
    wrong: list[str] = []
    for verb, excluded in (("INSERT", _NOT_INSERTED), ("UPDATE", _NOT_UPDATED)):
        table_wide = bind.execute(
            sa.text("SELECT has_table_privilege(:r, 'public.extension_tokens', :v)"),
            {"r": _APP_ROLE, "v": verb},
        ).scalar_one()
        if table_wide:
            wrong.append(f"{verb} is still table-wide (PUBLIC or a membership?)")
        for column in _columns(bind):
            held = bind.execute(
                sa.text("SELECT has_column_privilege(:r, 'public.extension_tokens', :c, :v)"),
                {"r": _APP_ROLE, "c": column, "v": verb},
            ).scalar_one()
            if held == (column in excluded):
                wrong.append(f"{verb}({column}) = {held}")
    if wrong:
        raise RuntimeError(
            "0148: the application role's privileges on extension_tokens are not "
            "what this migration wrote: " + "; ".join(wrong)
        )


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("ALTER TABLE extension_tokens ADD COLUMN review_demo boolean NOT NULL DEFAULT false")
    op.execute(
        "ALTER TABLE extension_tokens ADD COLUMN born_from uuid "
        "CONSTRAINT fk_extension_tokens_born_from "
        "REFERENCES extension_tokens (id) ON DELETE CASCADE"
    )
    op.execute(
        "CREATE INDEX ix_extension_tokens_born_from ON extension_tokens (born_from) "
        "WHERE born_from IS NOT NULL"
    )
    op.execute(_CHECK)

    op.execute(_TRIGGER_FUNCTION)
    # A trigger function is invoked without an EXECUTE check, so this grants
    # nothing away: it is here so the function is not callable by hand by anybody
    # (PostgreSQL gives EXECUTE to PUBLIC by default), which is the rule every
    # function of this table follows since 0060.
    op.execute("REVOKE ALL ON FUNCTION app_revoke_review_demo_families() FROM PUBLIC")
    op.execute(_TRIGGER)

    columns = _columns(bind)
    inserted = ", ".join(c for c in columns if c not in _NOT_INSERTED)
    updated = ", ".join(c for c in columns if c not in _NOT_UPDATED)
    op.execute(f"REVOKE INSERT, UPDATE ON extension_tokens FROM {_APP_ROLE}")
    op.execute(f"GRANT INSERT ({inserted}) ON extension_tokens TO {_APP_ROLE}")
    op.execute(f"GRANT UPDATE ({updated}) ON extension_tokens TO {_APP_ROLE}")
    _read_back(bind)

    convalidated = bind.execute(
        sa.text(
            "SELECT convalidated FROM pg_constraint "
            "WHERE conname = 'ck_extension_tokens_review_demo_is_legacy'"
        )
    ).scalar_one()
    if not convalidated:
        raise RuntimeError("0148: ck_extension_tokens_review_demo_is_legacy is not validated")
    print(
        f"0148 · extension_tokens.review_demo + born_from; aerset_app INSERT on "
        f"{len(columns) - len(_NOT_INSERTED)} of {len(columns)} columns, UPDATE on "
        f"{len(columns) - len(_NOT_UPDATED)}; the demo cascade is a trigger."
    )


def downgrade() -> None:
    op.execute(f"REVOKE INSERT, UPDATE ON extension_tokens FROM {_APP_ROLE}")
    op.execute("DROP TRIGGER IF EXISTS extension_tokens_review_demo_cascade ON extension_tokens")
    op.execute("DROP FUNCTION IF EXISTS app_revoke_review_demo_families()")
    op.execute(
        "ALTER TABLE extension_tokens DROP CONSTRAINT IF EXISTS "
        "ck_extension_tokens_review_demo_is_legacy"
    )
    op.execute("DROP INDEX IF EXISTS ix_extension_tokens_born_from")
    op.execute("ALTER TABLE extension_tokens DROP COLUMN IF EXISTS born_from")
    op.execute("ALTER TABLE extension_tokens DROP COLUMN IF EXISTS review_demo")
    # Back to the table-wide grants 0026 left, which is what the table held
    # before this file.
    op.execute(f"GRANT INSERT, UPDATE ON extension_tokens TO {_APP_ROLE}")
