# SPDX-License-Identifier: AGPL-3.0-or-later
"""Initial multi-tenant schema: Better Auth (incl. organizations) + domain + RLS.

Tenancy model: a tenant IS a Better Auth organization. Domain rows carry
tenant_id and are protected by Row-Level Security, so isolation does not depend
on the application remembering a WHERE clause.

The API sets `app.tenant_id` on every transaction and connects as a
NOSUPERUSER/NOBYPASSRLS role. The global permit-rule catalog (tenant_id NULL)
is maintained by the owner role, which is why permit_rules is not FORCEd.

Revision ID: 0001
Revises:
Create Date: 2026-07-21
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

# Domain tables that carry tenant_id and get RLS.
TENANT_TABLES = (
    "projects",
    "locations",
    "equipment",
    "shoots",
    "permit_requests",
    "checklist_items",
    "portfolio_pieces",
    "tenant_rule_overrides",
)


def _tenant_columns() -> list[sa.Column]:
    return [
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Text,
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def upgrade() -> None:
    # ------------------------------------------------------------------ auth --
    op.create_table(
        "user",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("email", sa.Text, nullable=False, unique=True),
        sa.Column("emailVerified", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("image", sa.Text),
        sa.Column(
            "createdAt", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updatedAt", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_table(
        "session",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("expiresAt", sa.DateTime(timezone=True), nullable=False),
        sa.Column("token", sa.Text, nullable=False, unique=True),
        sa.Column(
            "createdAt", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updatedAt", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("ipAddress", sa.Text),
        sa.Column("userAgent", sa.Text),
        sa.Column("userId", sa.Text, sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False),
        # Better Auth organization plugin: which org the session is acting as.
        sa.Column("activeOrganizationId", sa.Text),
    )
    op.create_index("idx_session_userid", "session", ["userId"])
    op.create_table(
        "account",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("accountId", sa.Text, nullable=False),
        sa.Column("providerId", sa.Text, nullable=False),
        sa.Column("userId", sa.Text, sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False),
        sa.Column("accessToken", sa.Text),
        sa.Column("refreshToken", sa.Text),
        sa.Column("idToken", sa.Text),
        sa.Column("accessTokenExpiresAt", sa.DateTime(timezone=True)),
        sa.Column("refreshTokenExpiresAt", sa.DateTime(timezone=True)),
        sa.Column("scope", sa.Text),
        sa.Column("password", sa.Text),
        sa.Column(
            "createdAt", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updatedAt", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_table(
        "verification",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("identifier", sa.Text, nullable=False),
        sa.Column("value", sa.Text, nullable=False),
        sa.Column("expiresAt", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "createdAt", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updatedAt", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )

    # ---------------------------------------------------- organizations (tenant) --
    op.create_table(
        "organization",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("slug", sa.Text, nullable=False, unique=True),
        sa.Column("logo", sa.Text),
        sa.Column("metadata", sa.Text),
        sa.Column(
            "createdAt", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_table(
        "member",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column(
            "organizationId",
            sa.Text,
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("userId", sa.Text, sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.Text, nullable=False, server_default="member"),
        sa.Column(
            "createdAt", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("organizationId", "userId", name="uq_member_org_user"),
    )
    op.create_index("idx_member_user", "member", ["userId"])
    op.create_table(
        "invitation",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column(
            "organizationId",
            sa.Text,
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("email", sa.Text, nullable=False),
        sa.Column("role", sa.Text),
        sa.Column("status", sa.Text, nullable=False, server_default="pending"),
        sa.Column("expiresAt", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "inviterId", sa.Text, sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
    )
    op.create_index("idx_invitation_email", "invitation", ["email"])

    # --------------------------------------------------- tenant settings/plan --
    op.create_table(
        "tenant_settings",
        sa.Column(
            "tenant_id",
            sa.Text,
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("plan", sa.String(20), nullable=False, server_default="FREE"),
        sa.Column("subscription_status", sa.String(20), nullable=False, server_default="NONE"),
        sa.Column("stripe_customer_id", sa.String(100)),
        sa.Column("stripe_subscription_id", sa.String(100)),
        sa.Column("current_period_end", sa.DateTime(timezone=True)),
        sa.Column("public_enabled", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("custom_domain", sa.String(255), unique=True),
        sa.Column("headline", sa.String(300)),
        sa.Column("bio_md", sa.Text),
        sa.Column("contact_email", sa.String(255)),
        sa.Column("location_label", sa.String(200)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )

    # ------------------------------------------------------------- domain ----
    op.create_table(
        "projects",
        *_tenant_columns(),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("slug", sa.String(200), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("client", sa.String(200)),
        sa.Column("logline", sa.Text),
        sa.Column("storyline_md", sa.Text),
        sa.Column("created_by", sa.Text),
        sa.UniqueConstraint("tenant_id", "slug"),
    )
    op.create_index("idx_projects_tenant", "projects", ["tenant_id"])

    op.create_table(
        "locations",
        *_tenant_columns(),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("lat", sa.Float),
        sa.Column("lon", sa.Float),
        sa.Column("environment", sa.String(30), nullable=False),
        sa.Column("in_ctr", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("near_aerodrome", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("in_protected_area", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("notes", sa.Text),
    )
    op.create_index("idx_locations_tenant", "locations", ["tenant_id"])

    op.create_table(
        "equipment",
        *_tenant_columns(),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("brand", sa.String(100)),
        sa.Column("model", sa.String(200), nullable=False),
        sa.Column("serial", sa.String(100)),
        sa.Column("weight_g", sa.Integer),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("notes", sa.Text),
    )
    op.create_index("idx_equipment_tenant", "equipment", ["tenant_id"])

    op.create_table(
        "shoots",
        *_tenant_columns(),
        sa.Column(
            "project_id",
            UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "location_id",
            UUID(as_uuid=True),
            sa.ForeignKey("locations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("scheduled_date", sa.Date, nullable=False),
        sa.Column("is_night", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("notes", sa.Text),
        sa.Column("created_by", sa.Text),
    )
    op.create_index("idx_shoots_tenant", "shoots", ["tenant_id"])
    op.create_index("idx_shoots_project", "shoots", ["project_id"])

    op.create_table(
        "shoot_equipment",
        sa.Column(
            "shoot_id",
            UUID(as_uuid=True),
            sa.ForeignKey("shoots.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "equipment_id",
            UUID(as_uuid=True),
            sa.ForeignKey("equipment.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )

    # Permit rule catalog: tenant_id NULL = platform-maintained global rule.
    op.create_table(
        "permit_rules",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Text, sa.ForeignKey("organization.id", ondelete="CASCADE")),
        sa.Column("code", sa.String(50), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("authority", sa.String(200), nullable=False, server_default=""),
        sa.Column("description_md", sa.Text),
        sa.Column("lead_time_days", sa.Integer),
        sa.Column("conditions", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("checklist_label", sa.String(300), nullable=False),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("country", sa.String(2), nullable=False, server_default="ES"),
        sa.Column("source_url", sa.Text),
        sa.Column("reviewed_at", sa.Date),
        sa.Column("sort", sa.Integer, nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("tenant_id", "code"),
    )
    op.create_index("idx_permit_rules_tenant", "permit_rules", ["tenant_id"])
    # NULLs are distinct in Postgres unique constraints, so the composite one
    # above does not stop duplicate global rules. This partial index does.
    op.execute(
        "CREATE UNIQUE INDEX uq_permit_rules_global_code "
        "ON permit_rules (code) WHERE tenant_id IS NULL"
    )

    op.create_table(
        "tenant_rule_overrides",
        *_tenant_columns(),
        sa.Column("rule_code", sa.String(50), nullable=False),
        sa.Column("disabled", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.UniqueConstraint("tenant_id", "rule_code"),
    )
    op.create_index("idx_rule_overrides_tenant", "tenant_rule_overrides", ["tenant_id"])

    op.create_table(
        "permit_requests",
        *_tenant_columns(),
        sa.Column(
            "shoot_id",
            UUID(as_uuid=True),
            sa.ForeignKey("shoots.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rule_code", sa.String(50), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("authority", sa.String(200), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("deadline", sa.Date),
        sa.Column("submitted_at", sa.DateTime(timezone=True)),
        sa.Column("reference", sa.String(200)),
        sa.Column("notes", sa.Text),
        sa.UniqueConstraint("shoot_id", "rule_code"),
    )
    op.create_index("idx_permit_requests_shoot", "permit_requests", ["shoot_id"])
    op.create_index("idx_permit_requests_tenant", "permit_requests", ["tenant_id"])

    op.create_table(
        "checklist_items",
        *_tenant_columns(),
        sa.Column(
            "shoot_id",
            UUID(as_uuid=True),
            sa.ForeignKey("shoots.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("label", sa.String(300), nullable=False),
        sa.Column("section", sa.String(20), nullable=False),
        sa.Column("state", sa.String(10), nullable=False),
        sa.Column("sort", sa.Integer, nullable=False, server_default="0"),
    )
    op.create_index("idx_checklist_items_shoot", "checklist_items", ["shoot_id"])
    op.create_index("idx_checklist_items_tenant", "checklist_items", ["tenant_id"])

    op.create_table(
        "portfolio_pieces",
        *_tenant_columns(),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("slug", sa.String(200), nullable=False),
        sa.Column("summary", sa.Text),
        sa.Column("video_provider", sa.String(10), nullable=False),
        sa.Column("video_id", sa.String(50), nullable=False),
        sa.Column("thumbnail_url", sa.Text),
        sa.Column("credits_md", sa.Text),
        sa.Column(
            "project_id", UUID(as_uuid=True), sa.ForeignKey("projects.id", ondelete="SET NULL")
        ),
        sa.Column("published", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("sort", sa.Integer, nullable=False, server_default="0"),
        sa.UniqueConstraint("tenant_id", "slug"),
    )
    op.create_index("idx_portfolio_pieces_tenant", "portfolio_pieces", ["tenant_id"])

    # ---------------------------------------------------------------- RLS ----
    # Isolation is enforced by PostgreSQL, not by the application remembering a
    # WHERE clause. The API connects as a NOSUPERUSER/NOBYPASSRLS role and sets
    # app.tenant_id per transaction; a superuser connection would bypass all of
    # this, which is why the app role is separate from the migration owner.
    #
    # current_setting(..., true) is NULL when unset, so every policy fails
    # closed: no context means no rows.
    op.execute(
        """
        CREATE FUNCTION app_current_tenant() RETURNS text
        LANGUAGE sql STABLE AS $$
            SELECT nullif(current_setting('app.tenant_id', true), '')
        $$;
        """
    )

    for table in TENANT_TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        # FORCE: even the table owner is subject, so a misconfigured connection
        # cannot quietly turn isolation off.
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON "{table}"
            USING (tenant_id = app_current_tenant())
            WITH CHECK (tenant_id = app_current_tenant())
            """
        )

    # tenant_settings holds plan and billing identifiers: same isolation.
    op.execute("ALTER TABLE tenant_settings ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE tenant_settings FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_settings_isolation ON tenant_settings
        USING (tenant_id = app_current_tenant())
        WITH CHECK (tenant_id = app_current_tenant())
        """
    )

    # Resolving a custom domain happens BEFORE any tenant context exists, so it
    # cannot go through the table directly. This function exposes exactly one
    # fact — which tenant owns a published domain — and nothing else.
    op.execute(
        """
        CREATE FUNCTION app_tenant_by_domain(p_domain text) RETURNS text
        LANGUAGE sql STABLE SECURITY DEFINER AS $$
            SELECT tenant_id FROM tenant_settings
            WHERE custom_domain = lower(p_domain) AND public_enabled
        $$;
        """
    )

    # permit_rules: RLS ENABLED but NOT FORCED on purpose. The owner role
    # (migrations, catalog seeding) maintains the global rows with tenant_id
    # NULL; the application role only ever sees global + its own, and can only
    # write its own.
    op.execute("ALTER TABLE permit_rules ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY permit_rules_read ON permit_rules FOR SELECT
        USING (tenant_id IS NULL OR tenant_id = app_current_tenant())
        """
    )
    op.execute(
        """
        CREATE POLICY permit_rules_write ON permit_rules FOR ALL
        USING (tenant_id = app_current_tenant())
        WITH CHECK (tenant_id = app_current_tenant())
        """
    )

    # shoot_equipment has no tenant_id: it inherits isolation from the shoot.
    op.execute("ALTER TABLE shoot_equipment ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE shoot_equipment FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY shoot_equipment_isolation ON shoot_equipment
        USING (
            EXISTS (
                SELECT 1 FROM shoots s
                WHERE s.id = shoot_equipment.shoot_id
                  AND s.tenant_id = app_current_tenant()
            )
        )
        WITH CHECK (
            EXISTS (
                SELECT 1 FROM shoots s
                WHERE s.id = shoot_equipment.shoot_id
                  AND s.tenant_id = app_current_tenant()
            )
        )
        """
    )

    # Money is not editable by the application role. A tenant's own RLS policy
    # would otherwise let any bug in a settings endpoint self-upgrade the plan,
    # so plan/subscription columns are writable only through this function,
    # which is the single auditable path a billing webhook may use.
    op.execute(
        """
        CREATE FUNCTION app_apply_subscription(
            p_tenant text,
            p_plan text,
            p_status text,
            p_customer text DEFAULT NULL,
            p_subscription text DEFAULT NULL,
            p_period_end timestamptz DEFAULT NULL
        ) RETURNS void
        LANGUAGE sql SECURITY DEFINER AS $$
            UPDATE tenant_settings SET
                plan = p_plan,
                subscription_status = p_status,
                stripe_customer_id = coalesce(p_customer, stripe_customer_id),
                stripe_subscription_id = coalesce(p_subscription, stripe_subscription_id),
                current_period_end = coalesce(p_period_end, current_period_end),
                updated_at = now()
            WHERE tenant_id = p_tenant
        $$;
        """
    )

    # Grant the application role access to everything created above. Idempotent
    # and conditional so the migration also runs where the role is provisioned
    # by the platform (CNPG managed roles) or not at all.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aerset_app') THEN
                GRANT USAGE ON SCHEMA public TO aerset_app;
                GRANT SELECT, INSERT, UPDATE, DELETE
                    ON ALL TABLES IN SCHEMA public TO aerset_app;
                GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO aerset_app;

                -- Billing columns: readable, never writable by the app role.
                REVOKE UPDATE ON tenant_settings FROM aerset_app;
                GRANT UPDATE (
                    public_enabled, custom_domain, headline, bio_md,
                    contact_email, location_label, updated_at
                ) ON tenant_settings TO aerset_app;
                REVOKE EXECUTE ON FUNCTION app_apply_subscription(
                    text, text, text, text, text, timestamptz
                ) FROM PUBLIC;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    for table in (*TENANT_TABLES, "permit_rules", "shoot_equipment", "tenant_settings"):
        op.execute(f'ALTER TABLE IF EXISTS "{table}" DISABLE ROW LEVEL SECURITY')
    op.execute("DROP FUNCTION IF EXISTS app_tenant_by_domain(text)")
    op.execute(
        "DROP FUNCTION IF EXISTS app_apply_subscription(text, text, text, text, text, timestamptz)"
    )
    op.execute("DROP FUNCTION IF EXISTS app_current_tenant()")
    for table in (
        "portfolio_pieces",
        "checklist_items",
        "permit_requests",
        "tenant_rule_overrides",
        "permit_rules",
        "shoot_equipment",
        "shoots",
        "equipment",
        "locations",
        "projects",
        "tenant_settings",
        "invitation",
        "member",
        "organization",
        "verification",
        "account",
        "session",
        "user",
    ):
        op.drop_table(table)
