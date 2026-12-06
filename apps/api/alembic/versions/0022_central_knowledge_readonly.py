# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shared knowledge base becomes read-only to the application role.

Aerset's data splits in two, and the split is the whole basis of the agent's
safety story:

  CENTRAL   corpus_documents, corpus_chunks, equipment_models, protected_areas,
            aerodromes, aerodrome_frequencies. No `tenant_id`, no RLS, one copy
            for the platform. The AIP, the regulation corpus, the DJI catalogue
            — ingesting these per tenant would be absurd, and they are the part
            of the product that gets better for everyone at once.

  TENANT    projects, shoots, flights, equipment, locations, documents. Every
            one carries `tenant_id` with FORCE ROW LEVEL SECURITY.

`protected_areas` and `aerodromes` already followed the rule that central data
is **SELECT-only for the app role**, with the importer running as the owner —
which is stronger than a policy, because there is no policy to get wrong.
`corpus_documents`, `corpus_chunks` and `equipment_models` did not: the app role
held INSERT, UPDATE and DELETE on all three. Nothing used them, so nothing
broke; it was an inconsistency waiting for a caller.

**Amendment 2026-08-25 (wave 51, issue #211 audit): that first sentence was half
false, and it took the whole security pass to see it.** `aerodromes` did follow
the rule — 0018 wrote `REVOKE ALL` + `GRANT SELECT` and 0019 the same for
`aerodrome_frequencies`. `protected_areas` did NOT: 0002 wrote a bare
`GRANT SELECT` with no `REVOKE` in front of it, and a `GRANT` only adds. It reads
SELECT-only in production **by migration order and nothing else** (the table
predates 0026's `ALTER DEFAULT PRIVILEGES`), while in LOCAL — where
`infra/db/init/01-app-role.sql` sets that default before any table exists — the
table was born with full DML and `UPDATE protected_areas SET name = 'x'`
answered `UPDATE 3796`, not a silent zero. Migration **0100** closes it with the
same `REVOKE ALL` + `GRANT SELECT` shape (read back, because a revoke of a
privilege arriving by PUBLIC succeeds and changes nothing), and
`apps/api/tests/test_reference_data_is_read_only.py` is the guard that was
missing — it fails when any boundary-less table is left writable or
unclassified. The original sentence is kept above on purpose: 0100's header
quotes it verbatim as the claim it disproves.

**An AI-first product is exactly that caller.** The agent runs in the API
process, under the app role. Its retrieval reads the corpus, and the shared
knowledge is the one thing every tenant sees — so a write path reachable from
there is a way for one tenant's session to change what every other tenant is
told. Closing it costs nothing (the worker ingests as the owner, as it always
did) and removes the possibility rather than relying on nobody writing the code.

Kept deliberately narrow: this only revokes writes on CENTRAL tables. Tenant
tables are untouched — the app role must write those, and RLS is what scopes it.
"""

from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

#: Central reference data. `permit_rules` is NOT here on purpose: it is a hybrid,
#: global rows (`tenant_id IS NULL`) maintained by the owner plus per-tenant rules
#: the app role legitimately writes, which is why it is ENABLE'd but not FORCE'd.
CENTRAL_TABLES = (
    "corpus_documents",
    "corpus_chunks",
    "equipment_models",
)


def _apply(grant: str) -> None:
    for table in CENTRAL_TABLES:
        op.execute(
            f"""
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aerset_app')
                   AND EXISTS (SELECT 1 FROM pg_tables WHERE tablename = '{table}') THEN
                    REVOKE ALL ON {table} FROM aerset_app;
                    GRANT {grant} ON {table} TO aerset_app;
                END IF;
            END
            $$;
            """
        )


def upgrade() -> None:
    _apply("SELECT")


def downgrade() -> None:
    _apply("SELECT, INSERT, UPDATE, DELETE")
