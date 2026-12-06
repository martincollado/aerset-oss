# SPDX-License-Identifier: AGPL-3.0-or-later
"""PostGIS + pgvector, and the protected-area reference table.

`protected_areas` is platform reference data, like the global permit catalog:
one copy shared by every tenant, maintained by Aerset, never written by the
application role. So it carries no `tenant_id` and no RLS policy — instead the
app role is granted SELECT only, which is a stronger guarantee than a policy.

Source is MITECO via IEPNB (see README ADR-013). Its licence permits commercial
reuse with attribution, which is why a bulk import is defensible here and would
not be for ENAIRE's dataset.

Revision ID: 0002
Revises: 0001
Create Date: 2026-07-22
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # postgis: point-in-polygon for the protected-area lookup.
    # vector:  embeddings — nothing uses it yet, but enabling an extension on a
    #          live database later is a lock event, so it goes in with the rest.
    # uuidv7() needs no extension: PostgreSQL 18 ships it natively.
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "protected_areas",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        # Stable identifier from the source dataset, so a re-import updates in
        # place instead of duplicating.
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("source_id", sa.String(64), nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        # The regulation cares about the designation, not a boolean: a Parque
        # Nacional and a ZEPA are different paperwork with different authorities.
        sa.Column("designation", sa.Text),
        sa.Column("designation_code", sa.String(20)),
        # RD 1180/2018 art. 19.2 requires authorisation from the manager of the
        # specific space, so who to ask is the useful output.
        sa.Column("authority", sa.Text),
        sa.Column("region", sa.Text),
        # What the import saw, kept verbatim for debugging a bad classification.
        sa.Column("attributes", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        # Attribution obligations: the licence requires naming the source and
        # the vintage of the data being shown.
        sa.Column("dataset_vintage", sa.String(20)),
        sa.Column("imported_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("source", "source_id"),
    )

    # EPSG:4326 to match what IEPNB serves; no reprojection on import, and none
    # at query time either since the app only ever has lat/lon.
    op.execute("SELECT AddGeometryColumn('public','protected_areas','geom',4326,'MULTIPOLYGON',2)")
    op.execute("ALTER TABLE protected_areas ALTER COLUMN geom SET NOT NULL")
    op.execute("CREATE INDEX idx_protected_areas_geom ON protected_areas USING GIST (geom)")
    op.create_index("idx_protected_areas_source", "protected_areas", ["source"])

    # Read-only for the application role. The importer runs as the owner.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aerset_app') THEN
                GRANT SELECT ON protected_areas TO aerset_app;
                -- PostGIS puts its metadata views in the same schema; the role
                -- needs to read them for ST_* to plan.
                GRANT SELECT ON geometry_columns, spatial_ref_sys TO aerset_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.drop_table("protected_areas")
    # The extensions are left in place: dropping postgis would cascade to any
    # geometry column added since, and dropping an extension is not the kind of
    # thing a downgrade should do silently.
