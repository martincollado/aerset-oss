# SPDX-License-Identifier: AGPL-3.0-or-later
"""The daily expiry warning, and the studios it is right NOT to open (wave 80c).

Until this file existed `check_document_expiry` had no test that touched the
database at all — `test_recording.py` only checks that the scheduler wraps it, and
the copy of its mail is measured without Postgres in `test_mail_builders.py`. So
this file starts with the one question wave 80 put to all six per-tenant sweeps,
and it starts there rather than with the thresholds because that is what changed:

**a studio nobody is inside is skipped, and the skip is COUNTED.** The measurement
behind it is in `docs/decisiones/borrado-dossier.md` §7 — 7.658 of 8.535 local
studios with no member — and the argument for why skipping is correct rather than an
optimisation is in `aerset_worker.tenants`: everything this job writes is a
`notifications` row for the studio, and a studio's bell is read by its members.

The trap the assertion is shaped against is the same one the job's own header names
twice: `documents` is `FORCE ROW LEVEL SECURITY` and this worker connects as the
OWNER, so anything that goes wrong here goes wrong in GREEN — zero rows and no
error. That is why `skipped_without_members` is asserted against the database's own
count of member-less studios and not against a literal: the day `member` gains RLS
(it has none today, and migration 0126's second probe reads the flag back), that
number becomes every studio on the platform while `tenants` goes to zero, and this
is the shape that catches it.

**Writing this file MEASURED a second thing, and it is fixed in the job rather than
worked around here.** On a laptop the owner role is a SUPERUSER, which bypasses
row-level security whatever `FORCE` says — so the job's two `SELECT`s, which had no
`tenant_id` predicate of their own, answered the whole table once per tenant and the
job wrote every studio's certificate onto every other studio's panel. The local
database held **59 such rows against 2 honest ones** on 2026-09-12 and they were
purged with the same predicate that names them (a `DOCUMENT_EXPIRY` notice whose
`doc:<id>` is not a document of that studio). Both queries now carry the belt.

It SKIPS — never silently passes — when Postgres is not reachable.
"""

import uuid
from datetime import date, timedelta

import pytest
import structlog.testing
from aerset_worker.jobs.document_expiry import HORIZON_DAYS, check_document_expiry
from sqlalchemy import text

from tests.conftest import an_owner, owning_factory

#: Twenty days out is INSIDE the horizon and lands on the 30-day stage, whose
#: severity is `INFO`. That is deliberate: `INFO` is the one stage the job does not
#: mail, so these tests exercise the walk and the write without a mailer in the way.
DAYS_OUT = 20


@pytest.fixture
async def factory():
    """The rows this file writes, and the ONE way they are removed (`conftest.py`)."""
    async with owning_factory(
        probes=("SELECT 1 FROM documents LIMIT 0",),
        reason="Postgres no está disponible",
    ) as owned:
        yield owned


async def _a_studio(factory, *, owner: bool = True) -> str:
    """A studio of its own per test, REMEMBERED so the teardown can name it.

    `owner=False` builds the studio this product cannot make and the local database
    is nonetheless full of: an `organization` with no `member`. It has one reader,
    the test below.
    """
    tenant = factory.studio(f"doc-{uuid.uuid4().hex[:10]}")
    async with factory() as session:
        await session.execute(
            text("INSERT INTO organization (id, name, slug) VALUES (:t, :t, :t)"), {"t": tenant}
        )
        await session.commit()
    if owner:
        await an_owner(factory, tenant)
    return tenant


async def _a_paper(factory, tenant: str, *, title: str, expires_in_days: int) -> str:
    """One document with an expiry, written under its own tenant context.

    Without the `set_config` the `INSERT` itself is refused by the `FORCE` policy,
    which is the honest way round: a fixture that could write without the context
    would be writing rows the product cannot.
    """
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        row = await session.execute(
            text(
                "INSERT INTO documents (id, tenant_id, category, kind, title, storage_key, "
                "  filename, size_bytes, expires_on) "
                "VALUES (gen_random_uuid(), :t, 'PILOT', 'OTHER', :title, :key, 'doc.pdf', 10, "
                "  :expires) RETURNING id"
            ),
            {
                "t": tenant,
                "title": title,
                "key": f"{tenant}/documents/{uuid.uuid4().hex}.pdf",
                "expires": date.today() + timedelta(days=expires_in_days),
            },
        )
        document_id = row.scalar_one()
        await session.commit()
    return str(document_id)


async def _notices(factory, tenant: str) -> list[dict]:
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        rows = (
            await session.execute(
                text(
                    "SELECT kind, severity, title, dedupe_key FROM notifications "
                    "WHERE tenant_id = :t ORDER BY dedupe_key"
                ),
                {"t": tenant},
            )
        ).mappings()
        return [dict(r) for r in rows]


async def test_a_studio_with_no_member_is_skipped_and_COUNTED(factory) -> None:
    """The wave-80 `WHERE`, both halves, over the SAME certificate in two studios.

    The twin is what makes this a test rather than an observation: «the empty studio
    was warned about nothing» is also exactly what a job with no RLS context says,
    about everybody. So the identical document is put in a studio somebody is inside
    and that one has to produce its notice.
    """
    alone = await _a_studio(factory, owner=False)
    inhabited = await _a_studio(factory)
    for tenant in (alone, inhabited):
        await _a_paper(factory, tenant, title="Seguro RC", expires_in_days=DAYS_OUT)

    with structlog.testing.capture_logs() as lines:
        await check_document_expiry(factory)

    assert await _notices(factory, alone) == []
    warned = await _notices(factory, inhabited)
    assert len(warned) == 1, warned
    assert warned[0]["kind"] == "DOCUMENT_EXPIRY"
    assert warned[0]["severity"] == "INFO"
    assert warned[0]["dedupe_key"].endswith(f":{HORIZON_DAYS}")
    # Exactly one, and it is OURS: this is also the assertion that keeps the belt
    # added to the job's queries honest. Without `tenant_id = :tenant` there, a
    # superuser connection puts every studio's papers here too.
    assert warned[0]["title"] == "Seguro RC"

    async with factory() as session:
        really_empty = (
            await session.execute(
                text(
                    'SELECT count(*) FROM "organization" o WHERE NOT EXISTS '
                    '(SELECT 1 FROM member m WHERE m."organizationId" = o.id)'
                )
            )
        ).scalar_one()
    report = next(line for line in lines if line["event"] == "document_expiry_checked")
    assert report["skipped_without_members"] == really_empty >= 1
    assert report["tenants"] >= 1


async def test_a_paper_outside_the_horizon_is_not_warned_about(factory) -> None:
    """The half that makes the horizon a horizon.

    Without it the test above would pass over a job that warns about everything,
    which is the other way a warning system stops being one.
    """
    tenant = await _a_studio(factory)
    await _a_paper(factory, tenant, title="Seguro lejano", expires_in_days=HORIZON_DAYS + 5)

    await check_document_expiry(factory)

    assert await _notices(factory, tenant) == []
