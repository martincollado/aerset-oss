# SPDX-License-Identifier: AGPL-3.0-or-later
"""Published radio frequencies per aerodrome.

What an operator gets: the WHOLE communications table, not just the one number
ENAIRE's viewer happens to expose. That distinction is the reason this table
exists. servAIS publishes exactly one frequency per CTR — whichever service
ENAIRE picked as the contact one, TWR for Santander and APP for Badajoz — and
that is often not the useful one. For LEXJ the viewer gives TWR 118.105 while
the frequency an operator actually monitors is APP 118.375, because approach is
where the traffic talk is.

SOURCE: OurAirports, **public domain**, the same source and the same reasoning
as `aerodromes` (migration 0018). The AIP's own AIXM datasets were checked first
and carry **no frequencies at all** — `RadioCommunicationChannel`, `Service`,
`Unit` and `callSign` appear zero times in a 6.6 MB aerodrome dataset — so the
full table exists only in the AIP text pages, which are covered by ENAIRE's
prohibition on reproducing the site's databases. Copying them is the one thing
this project has consistently refused to do.

WHAT THIS COSTS, stated so nobody rediscovers it as a bug:

- **Fewer rows.** 190 for Spain against the AIP's full tables. LEXJ gets APP,
  TWR and GND; its ATIS (127.530) and the emergency 121.500 are missing.
- **25 kHz notation.** OurAirports stores 118.1 where the AIP prints channel
  118.105. Those are the SAME assignment written two ways — an 8.33 kHz channel
  designator is not the carrier — but it means this table cannot be presented as
  the authoritative channel list. `notation` records which one a row is in, and
  the UI links to the AIP for the authoritative text.

`frequency_mhz` is TEXT, not a float. These are published identifiers that
happen to look numeric; parsing "118.1" into a float and formatting it back is
how a channel designator loses its trailing digit.

REFERENCE DATA, NOT TENANT DATA — no `tenant_id`, no RLS policy, app role holds
SELECT only, importer runs as the owner. Same shape as `aerodromes`.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "aerodrome_frequencies",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "aerodrome_id",
            UUID(as_uuid=True),
            # A frequency with no aerodrome is unreadable, so it goes with it.
            sa.ForeignKey("aerodromes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # The source's own row identifier, so a re-import updates in place.
        sa.Column("source_id", sa.String(64), nullable=False, unique=True),
        # TWR | APP | GND | ATIS | AFIS | CTAF | RADIO … passed through from the
        # source rather than mapped: this vocabulary is ICAO's, and inventing our
        # own names for services a pilot already knows helps nobody.
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("description", sa.Text),
        # TEXT on purpose — see the module docstring.
        sa.Column("frequency", sa.String(20), nullable=False),
        # MHZ | CHANNEL. Which notation `frequency` is written in. Never NULL
        # from this importer (the source is 25 kHz throughout) but nullable so a
        # future source that cannot say does not have to lie.
        sa.Column("notation", sa.String(10)),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("dataset_vintage", sa.String(40)),
        sa.Column("imported_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    # The only query this table serves: "everything published for this airfield".
    op.create_index(
        "idx_aerodrome_frequencies_aerodrome", "aerodrome_frequencies", ["aerodrome_id"]
    )

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aerset_app') THEN
                REVOKE ALL ON aerodrome_frequencies FROM aerset_app;
                GRANT SELECT ON aerodrome_frequencies TO aerset_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.drop_index("idx_aerodrome_frequencies_aerodrome", table_name="aerodrome_frequencies")
    op.drop_table("aerodrome_frequencies")
