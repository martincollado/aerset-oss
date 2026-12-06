# SPDX-License-Identifier: AGPL-3.0-or-later
"""The storage ADD-ON is written by the Stripe webhook, through a definer (#383, F3).

Revision ID: 0162
Revises: 0161
Create Date: 2026-10-02

## What

A studio on a paid plan may add blocks of 50 GB of media capacity
(`entitlements.STORAGE_ADDON_BLOCK_BYTES`), sold as a QUANTITY line of the same
Stripe subscription as its plan. What the studio holds lands in
`tenant_storage.extra_blocks` / `extra_bytes` (0161), and **the app role cannot
write them**: it holds `SELECT` on that table and nothing else, read back by 0161.

The one door is `app_apply_storage_addon(tenant, blocks, bytes)`, `SECURITY
DEFINER`, the shape of `app_apply_subscription()`: the webhook calls it with what
the SUBSCRIPTION says (Stripe is the authority on money), so a bug in a settings
endpoint cannot hand a studio a terabyte. It turns 0052's switch on for its one
statement and returns the rows it touched, so a write that hit nothing is logged
instead of answered with a 200. A tenant that no longer exists writes nothing and
returns 0 (a webhook for a deleted studio must not raise: Stripe would retry it
for three days).

The range is checked INSIDE the function — 0 to `STORAGE_ADDON_MAX_BLOCKS` blocks
and their bytes — so a typo in a Price's metadata cannot pass a petabyte through.

`EXECUTE` goes to `aerset_app` (the webhook runs as the app role, like
`app_apply_subscription`) and to nobody else; both read back.
"""

import sqlalchemy as sa
from alembic import op

revision = "0162"
down_revision = "0161"
branch_labels = None
depends_on = None

_APP_ROLE = "aerset_app"
_AGENT_ROLE = "aerset_agent"
_SIGNATURE = "app_apply_storage_addon(text, integer, bigint)"
#: `entitlements.STORAGE_ADDON_MAX_BLOCKS` and the block size, written here because
#: a migration cannot import the domain. `test_storage_addon.py` crosses them.
_MAX_BLOCKS = 80
_BLOCK_BYTES = 50_000_000_000

_APPLY = f"""
CREATE OR REPLACE FUNCTION public.app_apply_storage_addon(
    p_tenant text, p_blocks int, p_bytes bigint
)
RETURNS int
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    n int;
BEGIN
    IF p_blocks IS NULL OR p_bytes IS NULL OR p_blocks < 0 OR p_blocks > {_MAX_BLOCKS}
       OR p_bytes <> p_blocks::bigint * {_BLOCK_BYTES} THEN
        RAISE EXCEPTION 'storage add-on out of range: % blocks, % bytes', p_blocks, p_bytes;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.organization o WHERE o.id = p_tenant) THEN
        RETURN 0;
    END IF;
    PERFORM set_config('app.platform', 'on', true);
    INSERT INTO public.tenant_storage AS ts (tenant_id, extra_blocks, extra_bytes)
    VALUES (p_tenant, p_blocks, p_bytes)
    ON CONFLICT (tenant_id) DO UPDATE
        SET extra_blocks = EXCLUDED.extra_blocks,
            extra_bytes = EXCLUDED.extra_bytes,
            updated_at = now();
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN n;
END
$$
"""


def _can_execute(conn, role: str) -> bool:
    return bool(
        conn.execute(
            sa.text("SELECT has_function_privilege(:r, :f, 'EXECUTE')"),
            {"r": role, "f": _SIGNATURE},
        ).scalar()
    )


def _role_exists(conn, role: str) -> bool:
    return bool(
        conn.execute(sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}).scalar()
    )


def upgrade() -> None:
    conn = op.get_bind()
    op.execute(_APPLY)
    op.execute(f"REVOKE ALL ON FUNCTION {_SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {_SIGNATURE} TO {_APP_ROLE}")
    if not _can_execute(conn, _APP_ROLE):
        raise RuntimeError(f"0162: {_APP_ROLE} cannot execute {_SIGNATURE}: the webhook would fail")
    if _role_exists(conn, _AGENT_ROLE) and _can_execute(conn, _AGENT_ROLE):
        raise RuntimeError(f"0162: {_AGENT_ROLE} can execute {_SIGNATURE}")
    acl = conn.execute(
        sa.text("SELECT proacl::text FROM pg_proc WHERE oid = to_regprocedure(:f)"),
        {"f": _SIGNATURE},
    ).scalar()
    if acl is None or any(e.startswith("=") for e in acl.strip("{}").split(",")):
        raise RuntimeError(f"0162: {_SIGNATURE} is executable by PUBLIC ({acl})")
    print(
        f"0162 · {_SIGNATURE}: the add-on's one writer, EXECUTE to {_APP_ROLE} only "
        f"(read back: {acl})."
    )


def downgrade() -> None:
    op.execute(f"DROP FUNCTION IF EXISTS {_SIGNATURE}")
