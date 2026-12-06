# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each piece of kit gets a SHORT code for its label, and may remember a label size (#371).

Revision ID: 0157
Revises: 0156

## Why

The QR of #281 encodes `<origin>/studio/equipo?pieza=<uuid>` — 79 bytes on
production, a version-5 symbol of 37 x 37 modules. Stuck on a battery it has to be
small, and at a fixed printed width every module it does not need is a module that
gets smaller and harder to read. `<origin>/q/<code>` is 32 bytes: version 3 at
level M (29 x 29). The long address keeps working; a label printed before this
migration still opens its piece.

## `equipment.code`

Seven characters of Crockford's base32 (`aerset_domain/equipment_code.py` says
why seven and why that alphabet), **unique across the whole platform** — one index,
not one per tenant, because the URL carries no tenant and a code must open ONE
piece. It is looked up UNDER RLS, so another studio's code answers exactly what a
code nobody has answers (a 404): no oracle across tenants.

- **Drawn in the database** by `app_new_equipment_code()`, the column's DEFAULT, so
  every path that inserts a piece — the API, the seed, a test, the panel — gets one
  without remembering to. Random from `gen_random_uuid()` (a v4 UUID, PostgreSQL's
  cryptographic generator): seven of its fully random bytes, five bits each, so the
  draw is uniform over the 32 letters (256 is a multiple of 32: no modulo bias). A
  collision with an existing code is the unique index's to catch, and the route
  draws again (`routes/equipment.py`).
- **Backfilled by the DDL itself**: `ADD COLUMN … DEFAULT <volatile function>`
  rewrites the table and evaluates the default per row. A rewrite is not a query, so
  `FORCE` does not hide rows from it — the trap that has bitten this table before
  (0090, 0091, 0092) cannot leave a row without a code. The duplicate check that
  follows IS a query, so it runs with `FORCE` lifted and proved lifted, the 0090
  shape, and puts it back before asserting anything.
- **Stamped**: a printed label is a promise, so a code never changes. A trigger
  refuses an `UPDATE` that moves it, whoever runs it (the app role holds a
  table-level `UPDATE` on `equipment`, so a column grant could not say this).
  Re-issuing a code would be an operation by hand, as the owner, trigger disabled.
- `CHECK` on the shape, so a code that `normalize()` could never produce cannot be
  stored either.

## `equipment.label_size_mm`

The side of the square adhesive label the owner chose for this piece, in mm; `NULL`
= automatic (`apps/web/src/lib/label-size.ts` decides from the payload, the
category and the scan distance). Only ever written by its own route
(`PUT /v1/equipment/{id}/label-size`), never by the inventory's `PATCH`, which
writes every field of its body and would reset it from a client that does not know
it. `CHECK` 10-100 mm.

## Grants, read back

- `app_new_equipment_code()`: `EXECUTE` revoked from `PUBLIC`, granted to
  `aerset_app` (an INSERT evaluates the default as the inserting role). The agent's
  role inserts no kit and gets nothing.
- The trigger's function: revoked from `PUBLIC`; a trigger runs without an
  `EXECUTE` check on the role that fires it.
- `aerset_app` must be able to `UPDATE label_size_mm`; asserted, because a column
  that a route writes and the role cannot is a `permission denied` that takes the
  whole statement with it (the 0055/0090 trap).
"""

import sqlalchemy as sa
from alembic import op

revision = "0157"
down_revision = "0156"
branch_labels = None
depends_on = None

_APP_ROLE = "aerset_app"
_AGENT_ROLE = "aerset_agent"

#: Crockford's base32 — the SAME literal as `aerset_domain.equipment_code.ALPHABET`,
#: crossed by `test_equipment_code.py`. A migration imports from no module.
_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_LENGTH = 7

_NEW_CODE = f"""
CREATE FUNCTION app_new_equipment_code() RETURNS text
LANGUAGE plpgsql VOLATILE
SET search_path = pg_catalog, public
AS $$
DECLARE
    alphabet constant text := '{_ALPHABET}';
    raw bytea := uuid_send(gen_random_uuid());
    -- Bytes 0-5 and 10 of a v4 UUID are fully random; 6 carries the version
    -- nibble and 8 the variant bits, so they are skipped.
    positions constant int[] := ARRAY[0, 1, 2, 3, 4, 5, 10];
    code text := '';
    p int;
BEGIN
    FOREACH p IN ARRAY positions LOOP
        code := code || substr(alphabet, (get_byte(raw, p) % 32) + 1, 1);
    END LOOP;
    RETURN code;
END
$$
"""

_STAMPED = """
CREATE FUNCTION app_equipment_code_is_stamped() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF NEW.code IS DISTINCT FROM OLD.code THEN
        RAISE EXCEPTION 'the code of a piece of kit is printed on its label and never changes'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$
"""


def _role_exists(conn: sa.Connection, role: str) -> bool:
    return bool(
        conn.execute(
            sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}
        ).scalar_one_or_none()
    )


def _dedupe(conn: sa.Connection) -> tuple[int, int]:
    """Re-draw any duplicate the rewrite produced, with `FORCE` provably lifted."""
    op.execute("ALTER TABLE equipment NO FORCE ROW LEVEL SECURITY")
    still_forced = conn.execute(
        sa.text("SELECT relforcerowsecurity FROM pg_class WHERE oid = 'public.equipment'::regclass")
    ).scalar_one()
    if still_forced:
        raise RuntimeError(
            "0157: could not lift FORCE on `equipment`; a duplicate check under it "
            "would count what RLS shows, not what is there."
        )
    redrawn = 0
    for _ in range(20):
        moved = conn.execute(
            sa.text(
                "UPDATE equipment SET code = app_new_equipment_code() "
                "WHERE id IN (SELECT id FROM (SELECT id, row_number() OVER "
                "(PARTITION BY code ORDER BY id) AS n FROM equipment) d WHERE n > 1)"
            )
        ).rowcount
        redrawn += moved
        if not moved:
            break
    rows = conn.execute(sa.text("SELECT count(*) FROM equipment")).scalar_one()
    without = conn.execute(
        sa.text("SELECT count(*) FROM equipment WHERE code IS NULL")
    ).scalar_one()
    op.execute("ALTER TABLE equipment FORCE ROW LEVEL SECURITY")
    if without:
        raise RuntimeError(f"0157: {without} of {rows} pieces were left without a code.")
    return rows, redrawn


def upgrade() -> None:
    conn = op.get_bind()

    op.execute(_NEW_CODE)
    op.execute("REVOKE ALL ON FUNCTION app_new_equipment_code() FROM PUBLIC")

    # The rewrite evaluates the volatile default once per existing row.
    op.execute(
        "ALTER TABLE equipment ADD COLUMN code text NOT NULL DEFAULT app_new_equipment_code()"
    )
    rows, redrawn = _dedupe(conn)
    op.execute(
        "ALTER TABLE equipment ADD CONSTRAINT ck_equipment_code_shape "
        f"CHECK (code ~ '^[{_ALPHABET}]{{{_LENGTH}}}$')"
    )
    op.execute("CREATE UNIQUE INDEX uq_equipment_code ON equipment (code)")

    op.execute(_STAMPED)
    op.execute("REVOKE ALL ON FUNCTION app_equipment_code_is_stamped() FROM PUBLIC")
    op.execute(
        "CREATE TRIGGER equipment_code_is_stamped BEFORE UPDATE OF code ON equipment "
        "FOR EACH ROW EXECUTE FUNCTION app_equipment_code_is_stamped()"
    )

    op.add_column("equipment", sa.Column("label_size_mm", sa.SmallInteger(), nullable=True))
    op.execute(
        "ALTER TABLE equipment ADD CONSTRAINT ck_equipment_label_size_mm "
        "CHECK (label_size_mm IS NULL OR label_size_mm BETWEEN 10 AND 100)"
    )

    # --- the grants, read back -----------------------------------------------------
    app = "absent"
    if _role_exists(conn, _APP_ROLE):
        op.execute(f"GRANT EXECUTE ON FUNCTION app_new_equipment_code() TO {_APP_ROLE}")
        can_draw = conn.execute(
            sa.text(
                "SELECT has_function_privilege(:r, 'public.app_new_equipment_code()', 'EXECUTE')"
            ),
            {"r": _APP_ROLE},
        ).scalar_one()
        can_size = conn.execute(
            sa.text(
                "SELECT has_column_privilege(:r, 'public.equipment', 'label_size_mm', 'UPDATE')"
            ),
            {"r": _APP_ROLE},
        ).scalar_one()
        if not (can_draw and can_size):
            raise RuntimeError(
                f"0157: {_APP_ROLE} can draw a code: {can_draw}; can write label_size_mm: "
                f"{can_size}. Both are needed — inserting a piece evaluates the default as "
                "the app role, and the label-size route writes the column."
            )
        app = "EXECUTE app_new_equipment_code() + UPDATE label_size_mm"
    agent = "absent"
    if _role_exists(conn, _AGENT_ROLE):
        reaches = conn.execute(
            sa.text(
                "SELECT has_function_privilege(:r, 'public.app_new_equipment_code()', 'EXECUTE')"
            ),
            {"r": _AGENT_ROLE},
        ).scalar_one()
        if reaches:
            raise RuntimeError(f"0157: {_AGENT_ROLE} can draw equipment codes; it inserts no kit.")
        agent = "nothing"
    # PUBLIC is grantee 0 in an exploded ACL; a NULL ACL is the default, i.e. PUBLIC.
    still_public = (
        conn.execute(
            sa.text(
                "SELECT p.proname FROM pg_proc p "
                "JOIN pg_namespace n ON n.oid = p.pronamespace AND n.nspname = 'public' "
                "WHERE p.proname IN ('app_new_equipment_code', 'app_equipment_code_is_stamped') "
                "AND (p.proacl IS NULL OR EXISTS ("
                "  SELECT 1 FROM aclexplode(p.proacl) a WHERE a.grantee = 0))"
            )
        )
        .scalars()
        .all()
    )
    if still_public:
        raise RuntimeError(f"0157: still EXECUTE-able by PUBLIC: {sorted(still_public)}")

    print(
        f"0157: equipment.code on {rows} pieces ({redrawn} re-drawn), unique, stamped by a "
        f"trigger; equipment.label_size_mm 10-100 mm; {_APP_ROLE}: {app}; {_AGENT_ROLE}: {agent}."
    )


def downgrade() -> None:
    # The codes go with the column — every label printed with `/q/` stops opening.
    # The long `?pieza=` labels of #281 are untouched.
    op.execute("DROP TRIGGER IF EXISTS equipment_code_is_stamped ON equipment")
    op.execute("DROP FUNCTION IF EXISTS app_equipment_code_is_stamped()")
    op.execute("ALTER TABLE equipment DROP CONSTRAINT IF EXISTS ck_equipment_label_size_mm")
    op.drop_column("equipment", "label_size_mm")
    op.execute("DROP INDEX IF EXISTS uq_equipment_code")
    op.execute("ALTER TABLE equipment DROP CONSTRAINT IF EXISTS ck_equipment_code_shape")
    op.drop_column("equipment", "code")
    op.execute("DROP FUNCTION IF EXISTS app_new_equipment_code()")
