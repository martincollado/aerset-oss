# SPDX-License-Identifier: AGPL-3.0-or-later
"""A row of `documents` as the dossier plan reads it — ONE translation, three readers.

`dossier.build_plan` takes flat `AvailableDocument`s so it stays pure, and three
places hand it rows: the flight manual (`routes/shoots.py`), and the per-flight
papers (`routes/flight_papers.py`, the permit block and the per-date note). They
used to write the same eleven-field constructor three times, which is how a new
field reaches two of them and not the third. Since issue #302 there is a twelfth
field whose value is NOT on the row — the aircraft a policy names lives in
`document_equipment` (migration 0142) — so the translation needs a query and it
lives here, once.

## What the named aircraft are, and what they are not

What the OWNER says the policy names, read as it is TODAY. It is never a claim
of ours that the unit is insured (#223), and for a past flight it is today's
link, not the one on the day of the flight: the link has no history, exactly
like the document rows `flight_papers.py` reads.

**Only `INSURANCE` papers carry names**, filtered here again although the route
refuses to name kit on any other kind and the `PATCH` that moves a paper off
`INSURANCE` drops its links: a row written by any other path (a restore, a direct
write) must not make a manual read as a policy that names an aircraft. Same belt
as `routes/equipment.py::coverage_of`.

The join is on the tenant as well as running under RLS — the belt
`document_expiry` wears since a superuser on a laptop read every studio's papers.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_domain.dossier import AvailableDocument
from aerset_domain.enums import DocumentKind
from aerset_domain.persistence.models import Document, DocumentEquipment


async def named_aircraft(session: AsyncSession, tenant_id: str) -> dict[uuid.UUID, tuple[str, ...]]:
    """The aircraft each INSURANCE policy of this studio names, in ONE query.

    Ordered by when it was named and then by id, so the tuple is the same on
    every read (`now()` ties inside one transaction).
    """
    rows = await session.execute(
        select(DocumentEquipment.document_id, DocumentEquipment.equipment_id)
        .join(
            Document,
            (Document.id == DocumentEquipment.document_id)
            & (Document.tenant_id == DocumentEquipment.tenant_id),
        )
        .where(
            DocumentEquipment.tenant_id == tenant_id,
            Document.kind == DocumentKind.INSURANCE.value,
        )
        .order_by(DocumentEquipment.created_at, DocumentEquipment.equipment_id)
    )
    named: dict[uuid.UUID, list[str]] = {}
    for document_id, equipment_id in rows:
        named.setdefault(document_id, []).append(str(equipment_id))
    return {d: tuple(e) for d, e in named.items()}


def as_available(
    document: Document, named: Mapping[uuid.UUID, tuple[str, ...]]
) -> AvailableDocument:
    """One row, flattened for the plan, with the aircraft it names."""
    return AvailableDocument(
        id=str(document.id),
        category=document.category,
        kind=document.kind,
        title=document.title,
        filename=document.filename,
        content_type=document.content_type,
        storage_key=document.storage_key,
        expires_on=document.expires_on,
        confirmed=document.confirmed,
        equipment_id=str(document.equipment_id) if document.equipment_id else None,
        crew_member_id=str(document.crew_member_id) if document.crew_member_id else None,
        doc_number=document.doc_number,
        named_equipment_ids=named.get(document.id, ()),
    )


def all_available(
    documents: Iterable[Document], named: Mapping[uuid.UUID, tuple[str, ...]]
) -> list[AvailableDocument]:
    return [as_available(d, named) for d in documents]
