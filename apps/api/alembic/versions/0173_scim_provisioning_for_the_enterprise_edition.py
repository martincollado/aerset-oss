# SPDX-License-Identifier: AGPL-3.0-or-later
"""SCIM provisioning of the Enterprise edition: tokens, users and groups (open core F4, #614).

Revision ID: 0173
Revises: 0172

The tables belong to `ee/aerset_ee` (commercial licence) but Alembic owns EVERY table of the
product (CLAUDE.md, «Stack»), so they are created here. A core without `aerset_ee` carries them
empty and nothing reads them, the same arrangement as the plan columns Cloud reads.

## The four tables

- `scim_tokens`: the bearer an identity provider presents, per organization. Only the SHA-256
  is stored (`tokens.hash_token`, the definition every credential writer shares). A token is
  `aes_<organization id>.<secret>`: the organization is in the token so that the lookup runs
  under the ordinary tenant policy and these tables can be `FORCE`d, with no `SECURITY DEFINER`
  door in front of them. The claim is untrusted: it only picks the policy the hash lookup runs
  under, and the hash decides.
- `scim_users`: the identity the IdP keeps (`id`) and what it told us (`userName`, name, active).
  The membership itself is Better Auth's `member`/`invitation`, written by the SCIM routes
  (the one named exception to «Better Auth writes member», see ee/README.md).
- `scim_groups` and `scim_group_members`: directory records, returned to the IdP and stored.
  They do not grant anything: a group changes nobody's role.

## RLS: ENABLE and FORCE on all four, tenant policy

`tenant_id = app_current_tenant()`, `USING` and `WITH CHECK`. No definer reads them, so the
`extension_tokens` reason for leaving FORCE off does not apply. Account and studio deletion take
the rows through `ON DELETE CASCADE` on `organization` and `user` (as `api_keys`).

## Who reads these tables (the rule «al encender RLS, ¿quién más lee?»)

- `aerset_app` (the API, SCIM routes and the token management routes), under the policy.
  `scim_tokens`: SELECT, INSERT and UPDATE of `last_used_at`/`revoked_at`/`updated_at` only
  (revoking is the only write after birth; no DELETE: the row is the record of what was granted).
  The other three: SELECT, INSERT, UPDATE, DELETE.
- Nothing else. Not the agent (its tables are a written list, 0129: read back below), not the
  worker, not the back office. The next reader is enumerated here when it exists.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0173"
down_revision = "0172"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_APP_ROLE = "aerset_app"
_AGENT_ROLE = "aerset_agent"
_ALL = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
_TABLES = ("scim_tokens", "scim_users", "scim_groups", "scim_group_members")
_APP_NEEDS = {
    "scim_tokens": {"SELECT", "INSERT"},
    "scim_users": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "scim_groups": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "scim_group_members": {"SELECT", "INSERT", "DELETE"},
}


def _held(conn: sa.Connection, role: str, table: str) -> set[str]:
    return {
        privilege
        for privilege in _ALL
        if conn.execute(
            sa.text("SELECT has_table_privilege(:role, :tbl, :priv)"),
            {"role": role, "tbl": f"public.{table}", "priv": privilege},
        ).scalar_one()
    }


def _role_exists(conn: sa.Connection, role: str) -> bool:
    return bool(
        conn.execute(
            sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}
        ).scalar_one_or_none()
    )


def _tenant_id() -> sa.Column:
    return sa.Column(
        "tenant_id",
        sa.Text(),
        sa.ForeignKey("organization.id", ondelete="CASCADE"),
        nullable=False,
    )


def _id() -> sa.Column:
    return sa.Column(
        "id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")
    )


def _stamps() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def upgrade() -> None:
    conn = op.get_bind()

    op.create_table(
        "scim_tokens",
        _id(),
        _tenant_id(),
        sa.Column(
            "created_by", sa.Text(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("token_prefix", sa.String(24), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("default_role", sa.Text(), server_default="member", nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        *_stamps(),
        sa.UniqueConstraint("token_hash", name="uq_scim_tokens_token_hash"),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 80", name="ck_scim_tokens_name"),
        # SCIM never hands out `owner` (an owner is made inside the product).
        sa.CheckConstraint("default_role IN ('member', 'admin')", name="ck_scim_tokens_role"),
    )
    op.create_index("ix_scim_tokens_tenant_id", "scim_tokens", ["tenant_id"])

    op.create_table(
        "scim_users",
        _id(),
        _tenant_id(),
        sa.Column("user_name", sa.Text(), nullable=False),
        sa.Column("external_id", sa.Text()),
        sa.Column("display_name", sa.Text()),
        sa.Column("given_name", sa.Text()),
        sa.Column("family_name", sa.Text()),
        sa.Column("active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("role", sa.Text(), server_default="member", nullable=False),
        *_stamps(),
        sa.UniqueConstraint("tenant_id", "user_name", name="uq_scim_users_tenant_user_name"),
        sa.CheckConstraint("role IN ('member', 'admin')", name="ck_scim_users_role"),
        sa.CheckConstraint("user_name = lower(user_name)", name="ck_scim_users_user_name_lower"),
    )
    op.create_index("ix_scim_users_tenant_id", "scim_users", ["tenant_id"])

    op.create_table(
        "scim_groups",
        _id(),
        _tenant_id(),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("external_id", sa.Text()),
        *_stamps(),
        sa.UniqueConstraint("tenant_id", "display_name", name="uq_scim_groups_tenant_display_name"),
        sa.CheckConstraint("length(display_name) BETWEEN 1 AND 200", name="ck_scim_groups_name"),
    )
    op.create_index("ix_scim_groups_tenant_id", "scim_groups", ["tenant_id"])

    op.create_table(
        "scim_group_members",
        _tenant_id(),
        sa.Column(
            "group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("scim_groups.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("scim_users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )
    op.create_index("ix_scim_group_members_tenant_id", "scim_group_members", ["tenant_id"])
    op.create_index("ix_scim_group_members_user_id", "scim_group_members", ["user_id"])

    held: dict[str, set[str]] = {}
    for table in _TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_isolation ON {table} "
            "USING (tenant_id = app_current_tenant()) "
            "WITH CHECK (tenant_id = app_current_tenant())"
        )
        # The default privileges of 0026 hand every new table to the app role: start from nothing.
        op.execute(f"REVOKE ALL ON {table} FROM {_APP_ROLE}")
        op.execute(f"GRANT {', '.join(sorted(_APP_NEEDS[table]))} ON {table} TO {_APP_ROLE}")
    # Revoking a token is the only write after birth (`updated_at` rides along: the ORM stamps it).
    op.execute(f"GRANT UPDATE (last_used_at, revoked_at, updated_at) ON scim_tokens TO {_APP_ROLE}")

    for table in _TABLES:
        held[table] = _held(conn, _APP_ROLE, table)
        if held[table] != _APP_NEEDS[table]:
            raise RuntimeError(
                f"0173: {_APP_ROLE} holds {sorted(held[table])} on {table} at table level, "
                f"expected {sorted(_APP_NEEDS[table])}."
            )

    agent_held: dict[str, set[str]] = {}
    if _role_exists(conn, _AGENT_ROLE):
        for table in _TABLES:
            op.execute(f"REVOKE ALL ON {table} FROM {_AGENT_ROLE}")
            agent_held[table] = _held(conn, _AGENT_ROLE, table)
            if agent_held[table]:
                raise RuntimeError(
                    f"0173: {_AGENT_ROLE} can {sorted(agent_held[table])} on {table}; the "
                    "agent's tables are a written list (0129) and these are not on it."
                )

    print(
        "0173: scim_tokens, scim_users, scim_groups, scim_group_members created "
        f"(ENABLE + FORCE, tenant policy); {_APP_ROLE} holds "
        f"{ {t: sorted(h) for t, h in held.items()} }; {_AGENT_ROLE} holds nothing."
    )


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.drop_table(table)
