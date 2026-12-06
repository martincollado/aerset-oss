# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spain's aerodromes, heliports and landing sites.

What an operator gets from it: the answer to "what is that airfield next to my
shoot" without leaving the tool.

REFERENCE DATA, NOT TENANT DATA — the same shape as `protected_areas`: one shared
copy, no `tenant_id`, no RLS policy, and the app role holds SELECT only, which is
stronger than a policy. The importer runs as the owner.

**THE SOURCE IS NOT ENAIRE, AND THAT IS THE POINT.** ENAIRE publishes a richer
list (755 facilities, with the operating company and hours), but their legal
notice forbids reproducing the site's *databases* without prior written
authorisation, and its AIP section pulls `aip.enaire.es` and Insignia/servAIS
under those same terms by name. A stored copy of their table is precisely the
reproduction that clause forbids — the same reasoning that already keeps UAS
zones and NOTAM as live queries (README ADR-012).

The underlying facts — an airfield at a coordinate under an ICAO code — are not
theirs, and OurAirports publishes them in the public domain. So the inventory is
built from there: 582 rows instead of 755, no operator company, no hours code.
Where an ENAIRE-only field genuinely matters (CTR frequency, drone-coordination
phone) the answer is a LIVE query with attribution, never a stored copy — issue
#50.

`source` and `dataset_vintage` exist so this decision is auditable per row: if
authorisation ever arrives, which rows came from where is a query, not an
archaeology exercise.

`icao` is NOT unique and NOT the key: only 198 of the 582 have an ICAO code at
all. `source_id` is what makes a re-import update in place.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "aerodromes",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        # The source's own stable identifier, so re-importing updates in place.
        sa.Column("source_id", sa.String(64), nullable=False, unique=True),
        # Four-letter ICAO where there is one. NULL for most landing sites, and
        # NOT unique: the dataset carries duplicated codes for paired facilities.
        sa.Column("icao", sa.String(8)),
        sa.Column("iata", sa.String(8)),
        sa.Column("name", sa.Text, nullable=False),
        # AD (aerodrome/airport) | HP (heliport) | LS (landing site) |
        # ABANDONED. Mapped explicitly from the source's vocabulary rather than
        # passed through, because it drives what the operator is shown: a closed
        # airfield must never be presented like a live one.
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("lat", sa.Float, nullable=False),
        sa.Column("lon", sa.Float, nullable=False),
        # Metres. The source publishes feet; the importer converts.
        sa.Column("elevation_m", sa.Float),
        # Who runs it. NULL from the public-domain source, which does not carry
        # it — left empty rather than filled with something plausible.
        sa.Column("operator_name", sa.Text),
        sa.Column("city", sa.Text),
        # Operating hours code (H24, HJ…). NULL for now, same reason as the
        # operator: the public-domain source does not publish it.
        sa.Column("hours_code", sa.String(20)),
        # Everything the source returned, verbatim, for debugging a bad row
        # without re-fetching an upstream that may have changed underneath.
        sa.Column("attributes", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        # Attribution and freshness, the same pair `protected_areas` carries:
        # naming the source and its vintage is what makes showing third-party
        # data defensible, and it is also what lets a future switch of source be
        # audited row by row instead of guessed.
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("dataset_vintage", sa.String(40)),
        sa.Column("imported_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    # The query this table exists for is "what is near this shoot", so the index
    # is on the coordinate pair. PostGIS is available (migration 0002) but a
    # geometry column would be overkill: these are points, and the lookup is a
    # bounding box plus a distance sort.
    op.create_index("idx_aerodromes_position", "aerodromes", ["lat", "lon"])
    op.create_index("idx_aerodromes_icao", "aerodromes", ["icao"])
    op.create_index("idx_aerodromes_kind", "aerodromes", ["kind"])

    # Read-only for the application role; the importer runs as the owner.
    # Conditional so the migration also runs where the role is provisioned by the
    # platform (CNPG managed roles) or not at all.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aerset_app') THEN
                REVOKE ALL ON aerodromes FROM aerset_app;
                GRANT SELECT ON aerodromes TO aerset_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.drop_index("idx_aerodromes_kind", table_name="aerodromes")
    op.drop_index("idx_aerodromes_icao", table_name="aerodromes")
    op.drop_index("idx_aerodromes_position", table_name="aerodromes")
    op.drop_table("aerodromes")
