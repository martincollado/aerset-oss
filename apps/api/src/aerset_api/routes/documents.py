# SPDX-License-Identifier: AGPL-3.0-or-later
"""Operator documents: upload, list, download, expiry.

Bytes never travel in JSON and are never served from a public URL. A download
goes through this router so the session and the tenant are checked first — a
signed URL outlives its check, and these are somebody's insurance policy and
identity papers.

The expiry endpoint is the reason the feature exists. Warning that a certificate
expires "in 20 days" is what any calendar does; saying it expires BEFORE the
shoot on the 14th is what stops a cancelled job.

## Who can (issue #186 audit)

**Any member.** Insurance policies, licences and certificates belong to the
studio and their expiry is what decides whether one may fly: hiding them from
whoever flies would be hiding the check. The spending behind it —OCR is billed
per page— is bounded by the plan's quota, not by the role.

"""

import contextlib
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Annotated

import structlog
from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.ai_route import AiGatewayDown, gateway_route
from aerset_api.auth import CurrentPrincipal
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.documents.extract import SURFACE, extract_document
from aerset_api.model_for_request import served_model_for
from aerset_api.refusals import InvalidDocument, StoredFileMissing
from aerset_api.routes._helpers import get_tenant_owned_or_404
from aerset_api.tenancy import DOCUMENT_OCR, document_ocr_allowed, get_plan, record_usage
from aerset_domain.enums import (
    DOCUMENT_KINDS_BY_CATEGORY,
    DocumentCategory,
    DocumentKind,
    KindConfidence,
    OcrStatus,
)
from aerset_domain.errors import NotFoundError
from aerset_domain.language import Locale
from aerset_domain.messages import refusal
from aerset_domain.persistence.models import (
    CrewMember,
    Document,
    DocumentEquipment,
    Equipment,
    Shoot,
)
from aerset_domain.persistence.storage import (
    KIND_DOCUMENTS,
    ObjetoAusente,
    build_key,
    get_storage,
)

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/documents", tags=["documents"])

# Certificates and permissions are small. A cap keeps a mistaken video upload
# from filling the bucket.
MAX_BYTES = 15 * 1024 * 1024


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    category: str
    kind: str
    title: str
    #: Whose paper this is (issue #114). `None` = the operator's or unassigned,
    #: which is what everything uploaded before is worth and the right answer for
    #: a company policy. With crew assigned to a shoot, a PERSONAL qualification
    #: without this backs none of the pilots — see `aerset_domain.dossier`.
    crew_member_id: uuid.UUID | None = None
    holder: str | None
    issuer: str | None
    doc_number: str | None
    issued_on: date | None
    expires_on: date | None
    filename: str
    content_type: str | None
    size_bytes: int | None
    ocr_status: str
    ocr_extracted: dict | None
    confirmed: bool
    notes: str | None
    created_at: datetime
    #: The pieces of kit this paper NAMES (migration 0142, issue #281). Only an
    #: `INSURANCE` carries any; every other paper answers `[]`. What the owner said
    #: the policy names — never a claim of ours that those units are insured.
    #: Set with `PUT /v1/documents/{id}/equipment`, never with the `PATCH`.
    covered_equipment_ids: list[uuid.UUID]


class CoveredEquipment(BaseModel):
    """Which pieces of kit a policy names: the body of the PUT and its answer.

    The WHOLE set, not a delta: the form on `/studio/documentos` posts every box
    it paints, so «untick one» and «tick one» are the same request and a lost
    click cannot leave half of a change applied.
    """

    equipment_ids: list[uuid.UUID]


class DocumentUpdate(BaseModel):
    """What a human may correct after seeing the suggestion.

    `kind` has been here since issue #82 and it is the half that makes the rest
    honest: if the automatic reading proposes a kind, there has to be somewhere to
    correct it. It is validated against `DocumentKind`, not against the folder,
    because a `PATCH` does not send the folder and guessing it would be worse than
    checking nothing; the cross-check folder/kind is done by the upload, which
    does know both.
    """

    title: str | None = None
    kind: DocumentKind | None = None
    #: Assign the paper to a person, or take the assignment away with `null`. It
    #: is the action that fixes a «sin asignar» in the dossier.
    crew_member_id: uuid.UUID | None = None
    holder: str | None = None
    issuer: str | None = None
    doc_number: str | None = None
    issued_on: date | None = None
    expires_on: date | None = None
    notes: str | None = None
    confirmed: bool | None = None


def _storage():
    s = get_settings()
    return get_storage(
        s.storage_backend, local_dir=s.storage_local_dir, gcs_bucket=s.gcs_bucket or None
    )


async def _named_by(
    session: AsyncSession, tenant_id: str, document_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[uuid.UUID]]:
    """The kit each of these papers names, in ONE query (migration 0142).

    Ordered by when it was named and then by id, so the list comes out the same
    on every read — `now()` ties inside one transaction (CLAUDE.md, the `ORDER BY`
    on a `now()` column).
    """
    named: dict[uuid.UUID, list[uuid.UUID]] = {d: [] for d in document_ids}
    if not document_ids:
        return named
    rows = await session.execute(
        select(DocumentEquipment.document_id, DocumentEquipment.equipment_id)
        .where(
            DocumentEquipment.tenant_id == tenant_id,
            DocumentEquipment.document_id.in_(document_ids),
        )
        .order_by(DocumentEquipment.created_at, DocumentEquipment.equipment_id)
    )
    for document_id, equipment_id in rows:
        named[document_id].append(equipment_id)
    return named


def _out(doc: Document, named: list[uuid.UUID]) -> DocumentOut:
    """The row as the wire carries it: its columns plus what it names."""
    return DocumentOut.model_validate(
        {
            **{
                field: getattr(doc, field)
                for field in DocumentOut.model_fields
                if field != "covered_equipment_ids"
            },
            "covered_equipment_ids": named,
        }
    )


@router.get("", response_model=list[DocumentOut])
async def list_documents(session: DbSession, principal: CurrentPrincipal) -> list[DocumentOut]:
    rows = await session.execute(
        select(Document)
        .where(Document.tenant_id == principal.tenant_id)
        .order_by(Document.category, Document.kind, Document.created_at.desc())
    )
    docs = list(rows.scalars())
    named = await _named_by(session, principal.tenant_id, [d.id for d in docs])
    return [_out(d, named[d.id]) for d in docs]


def _validate_slot(
    category: str, kind: str, *, locale: Locale
) -> tuple[DocumentCategory, DocumentKind | None]:
    """Folder and kind, or a 422 — never any old string in the column.

    An empty `kind` returns `None`: it is «detéctalo tú», not an error. The folder
    is checked all the same, because which kinds are admissible depends on it.

    Until issue #82 `kind` was a free-text `Form()` going into a `varchar(40)`, so
    a form tampered with by hand put in whatever it liked and the row ended up
    outside every vocabulary **with not a single error**: no rule of the dossier
    reads it, so the document existed and backed nothing. 0066 puts the `CHECK`
    behind it; this is the front door, and it is the one that gives a message in
    the READER's language instead of a 500 from PostgreSQL.

    **`locale` is keyword-only and has no default** (issue #226). Its only caller
    is a route with a `principal`, so a default here would be a decision hiding in
    a signature — a refusal coming out in Spanish for somebody the API already
    knows reads English, with nothing going red. Without a default the
    interpreter is the guard and no sweep has to be remembered.
    """
    try:
        folder = DocumentCategory(category)
    except ValueError:
        raise InvalidDocument(
            refusal("document.unknown_folder", locale, category=category),
            code="document.unknown_folder",
        ) from None
    if not kind:
        return folder, None
    try:
        doc_kind = DocumentKind(kind)
    except ValueError:
        raise InvalidDocument(
            refusal("document.unknown_kind", locale, kind=kind),
            code="document.unknown_kind",
        ) from None
    if doc_kind not in DOCUMENT_KINDS_BY_CATEGORY[folder]:
        raise InvalidDocument(
            refusal("document.kind_not_in_that_folder", locale, kind=doc_kind.value),
            code="document.kind_not_in_that_folder",
        )
    return folder, doc_kind


def _kind_final(chosen: DocumentKind | None, extracted: dict, folder: DocumentCategory) -> str:
    """Which kind gets stored: **the person rules, and in their absence doubt rules.**

    Three cases and none of them is «the model decides»:

    - The person chose a kind ⇒ that one, always. The proposal is stored all the
      same in `ocr_extracted` and the screen shows it when they disagree, so it
      can be corrected in one click. Overwriting it would be taking away from
      somebody what they have just said about their own paper.
    - Nobody chose and the reading proposes with HIGH confidence ⇒ that proposal,
      with `confirmed = false`, exactly like the dates.
    - Nobody chose and the reading does not answer, or hesitates ⇒
      `UNCLASSIFIED`, which **backs no rule**. It is the difference between not
      knowing and saying it is «otra cosa»: `OTHER` backs the protected-space
      authorisation, so letting the doubtful fall there would put on record as
      supplied a paper nobody has supplied. `OcrStatus` already told FAILED from
      SKIPPED; this is the same thing one floor up.

    A MEDIUM confidence is deliberately not enough. It is a self-assessment by the
    model, not a measurement: the only thing that can be done with it is to decide
    whether it writes itself, and over a datum that changes the paperwork somebody
    is required to hold the bar is the high one.
    """
    if chosen is not None:
        return chosen.value
    proposed = extracted.get("kind")
    confidence = extracted.get("kind_confidence")
    if proposed and confidence == KindConfidence.HIGH.value:
        doc_kind = DocumentKind(proposed)
        # A proposal from the wrong folder is not «moved» between folders: the
        # folder was chosen by a person and the kind was not.
        if doc_kind in DOCUMENT_KINDS_BY_CATEGORY[folder]:
            return doc_kind.value
    return DocumentKind.UNCLASSIFIED.value


@router.post("", response_model=DocumentOut, status_code=201)
async def upload_document(
    request: Request,
    session: DbSession,
    principal: CurrentPrincipal,
    file: Annotated[UploadFile, File()],
    category: Annotated[str, Form()],
    # Empty = «detéctalo tú». It is the only way of uploading without choosing a
    # kind, and it is deliberately EXPLICIT: the dropdown carries that option, it
    # is not inferred from a field somebody forgot to send.
    kind: Annotated[str, Form()] = "",
    title: Annotated[str, Form()] = "",
) -> Document:
    folder, chosen_kind = _validate_slot(category, kind, locale=principal.locale)
    data = await file.read()
    if not data:
        raise InvalidDocument(refusal("document.empty", principal.locale), code="document.empty")
    if len(data) > MAX_BYTES:
        raise InvalidDocument(
            refusal("document.too_big", principal.locale, limit=MAX_BYTES // (1024 * 1024)),
            code="document.too_big",
        )

    key = build_key(principal.tenant_id, KIND_DOCUMENTS, file.filename or "documento")
    await _storage().put(key, data, file.content_type)

    def as_date(value) -> date | None:
        try:
            return date.fromisoformat(str(value)) if value else None
        except ValueError:
            return None

    # Storing the document is free on every plan; the machine reading is the paid
    # part. If OCR is not in the plan or the month's cap is spent, the upload
    # still succeeds — it just arrives without a suggestion, marked SKIPPED, and
    # the operator types the expiry by hand.
    #
    # **NO `DocumentKind` is skipped here, and that is a decision, not an
    # oversight.** The temptation is not to read what «does not expire» (an
    # operations manual), but the real data of the local environment say the kind
    # does not know:
    #
    #   - `OPERATOR_REGISTRATION` turns up WITH an expiry (a real AESA
    #     registration, 2029-07-08) and WITHOUT one (another registration,
    #     `expires_on` null). The same kind, both answers.
    #   - The kind is chosen by the person in a dropdown with `OTHER` as the
    #     catch-all, so an operations manual arrives as `OTHER` — and half the
    #     documentation that DOES expire arrives that way too.
    #
    # Skipping by kind would trade a spend for a false SKIPPED: the operator would
    # get no suggestion and the expiry would be typed by hand or not typed at all.
    # And the spend it would avoid no longer exists: with the crop to
    # `OCR_MAX_PAGES` a manual costs exactly what a certificate costs (~0,005 €),
    # which is precisely what made the extreme case absurd. If some day a kind
    # proves —with data, not with intuition— that it never carries a date, this is
    # the place to skip it.
    extracted: dict = {}
    if await document_ocr_allowed(session, principal.tenant_id, datetime.now(tz=UTC)):
        s = get_settings()
        # Which model reads depends on the plan (issue #99). The plan is asked for
        # again here instead of being taken out of `document_ocr_allowed`: that
        # function answers «may this be read?» and returning two things would turn
        # it into two questions with one single answer.
        model = await served_model_for(
            session, SURFACE, await get_plan(session, principal.tenant_id)
        )
        # Through the AI gateway the studio's own key reads (aerset#610). When that key
        # cannot be had the upload STILL succeeds, unread: falling back to the operator's
        # key would be spend off the studio's books, and a 503 here would leave the file
        # stored with no row (the storing above is free and already done).
        try:
            gateway = await gateway_route(request.app, principal.tenant_id)
            gateway_down = False
        except AiGatewayDown:
            gateway, gateway_down = None, True
        extraction = await extract_document(
            data,
            file.content_type,
            api_key="" if gateway_down else s.gemini_api_key,
            gateway=gateway,
            model=model.served,
            # The plan's reserve, which it falls back to if the provider answers
            # that the model is withdrawn (issue #230). What is priced below is
            # still `extraction.model`, which already names whoever ANSWERED.
            fallback_model=model.fallback,
        )

        # OCR is a paid Gemini call and the second-largest variable cost in the
        # product. Recorded with its real tokens, and only when the call
        # actually happened: SKIPPED means nothing was sent, and FAILED means we
        # have no metadata to price — neither is a zero-cost call, both are
        # unknown, and inventing a zero would flatter the margin.
        if extraction.status == "DONE" and extraction.model:
            await record_usage(
                session,
                principal.tenant_id,
                DOCUMENT_OCR,
                model=extraction.model,
                usage=extraction.usage,
                gateway_cost=extraction.gateway_cost,
            )
        status = extraction.status
        extracted = extraction.data or {}
    else:
        status = OcrStatus.SKIPPED.value

    doc = Document(
        tenant_id=principal.tenant_id,
        category=folder.value,
        kind=_kind_final(chosen_kind, extracted, folder),
        title=title or (file.filename or "Documento"),
        storage_key=key,
        filename=file.filename or "documento",
        content_type=file.content_type,
        size_bytes=len(data),
        ocr_status=status,
        ocr_extracted=extracted or None,
        # Suggested, NOT confirmed: `confirmed` stays false until a human says so.
        holder=extracted.get("holder"),
        issuer=extracted.get("issuer"),
        doc_number=extracted.get("number"),
        issued_on=as_date(extracted.get("issued_on")),
        expires_on=as_date(extracted.get("expires_on")),
    )
    session.add(doc)
    await session.flush()
    # A paper that was just uploaded names nothing yet: naming is a separate act
    # (`PUT …/equipment`), made once the kind is known to be an insurance.
    return _out(doc, [])


@router.patch("/{document_id}", response_model=DocumentOut)
async def update_document(
    document_id: uuid.UUID, body: DocumentUpdate, session: DbSession, principal: CurrentPrincipal
) -> DocumentOut:
    doc = await get_tenant_owned_or_404(session, Document, principal.tenant_id, document_id)
    fields = body.model_dump(exclude_unset=True)
    # The composite FK of 0068 already stops the paper being hung off a person
    # from another tenant, but it answers with an `IntegrityError`, i.e. a 500 and
    # a sentence from PostgreSQL. This is what turns it into a 422 somebody can
    # read. Same role as `clients.resolve_client`.
    if fields.get("crew_member_id") is not None:
        await get_tenant_owned_or_404(
            session, CrewMember, principal.tenant_id, fields["crew_member_id"]
        )
    for key, value in fields.items():
        # `str()` over the enum and not `mode="json"` over the whole dump: that
        # would turn the dates into strings too, and asyncpg rejects those against
        # a `date` column.
        setattr(doc, key, value.value if isinstance(value, DocumentKind) else value)
    if doc.kind != DocumentKind.INSURANCE.value:
        # A paper that stops being a policy stops naming kit, in the SAME
        # transaction (migration 0142). Leaving the links would make them revive
        # the day somebody sets the kind back, naming aircraft nobody re-ticked.
        await session.execute(
            delete(DocumentEquipment).where(
                DocumentEquipment.tenant_id == principal.tenant_id,
                DocumentEquipment.document_id == doc.id,
            )
        )
    await session.flush()
    named = await _named_by(session, principal.tenant_id, [doc.id])
    return _out(doc, named[doc.id])


@router.get("/{document_id}/equipment", response_model=CoveredEquipment)
async def get_covered_equipment(
    document_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> CoveredEquipment:
    """The pieces of kit this paper names (issue #281). `[]` for any non-policy."""
    doc = await get_tenant_owned_or_404(session, Document, principal.tenant_id, document_id)
    named = await _named_by(session, principal.tenant_id, [doc.id])
    return CoveredEquipment(equipment_ids=named[doc.id])


@router.put("/{document_id}/equipment", response_model=CoveredEquipment)
async def set_covered_equipment(
    document_id: uuid.UUID,
    body: CoveredEquipment,
    session: DbSession,
    principal: CurrentPrincipal,
) -> CoveredEquipment:
    """Say which pieces of kit this POLICY names — the whole set (issue #281).

    Three frontiers, each answered in the reader's language or as a 404:

    - **Only an `INSURANCE` names kit.** A licence or a manual that «covers» a
      drone is a sentence this product would then print on the inventory as a
      policy. An EMPTY set is accepted on any paper, because clearing is always
      safe and it is what a stale form posts.
    - **Every unit has to be this studio's.** A unit from another tenant is
      indistinguishable from one that does not exist (404, no oracle), and the
      composite key of 0142 would refuse it anyway — with a 500 and a sentence
      from PostgreSQL, which is what this check replaces.
    - **Duplicates collapse**: naming a drone twice says nothing more.

    DELETE then INSERT inside the request's transaction, so a failure half way
    leaves the previous set standing (`get_session` rolls back).
    """
    doc = await get_tenant_owned_or_404(session, Document, principal.tenant_id, document_id)
    wanted = list(dict.fromkeys(body.equipment_ids))
    if wanted and doc.kind != DocumentKind.INSURANCE.value:
        raise InvalidDocument(
            refusal("document.coverage_needs_an_insurance", principal.locale),
            code="document.coverage_needs_an_insurance",
        )
    if wanted:
        known = set(
            (
                await session.execute(
                    select(Equipment.id).where(
                        Equipment.tenant_id == principal.tenant_id, Equipment.id.in_(wanted)
                    )
                )
            ).scalars()
        )
        missing = [e for e in wanted if e not in known]
        if missing:
            raise NotFoundError("Equipment", missing[0])
    await session.execute(
        delete(DocumentEquipment).where(
            DocumentEquipment.tenant_id == principal.tenant_id,
            DocumentEquipment.document_id == doc.id,
        )
    )
    session.add_all(
        DocumentEquipment(tenant_id=principal.tenant_id, document_id=doc.id, equipment_id=e)
        for e in wanted
    )
    await session.flush()
    named = await _named_by(session, principal.tenant_id, [doc.id])
    return CoveredEquipment(equipment_ids=named[doc.id])


@router.get("/{document_id}/file")
async def download_document(
    document_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> Response:
    """The bytes of a document, or the two ways of not having them.

    ## A ghost is a 404 with its own sentence, not a 500

    A `documents` row whose object is no longer in the store used to answer a
    bare **500, `text/plain`, 21 bytes** — measured against the local stack on
    2026-08-14. A 500 says «we are broken» and this is not broken: the row
    exists, the file does not. It is the decision issue #129 took for the
    catalog photo and #172 took for the corpus, applied at last to the path that
    serves a customer's own insurance policy.

    The message is DIFFERENT from the one for a document that does not exist, and
    that is the point rather than politeness. They name different problems and
    they have different fixes: a wrong address is a wrong address, and a ghost is
    something we have to go and look at. One sentence covering both is how the
    incident ends up hidden behind the ordinary case — which is exactly the bug
    #129 found in the back office.

    ## And the store, never the route, decides which one it is

    `ObjetoAusente` and never an `except Exception`: a 403 or a bucket falling
    over answered as «that file is not there» hides an outage and sends whoever
    reads it to re-upload something that was never lost. The blackout stays a
    500, deliberately.

    ## The two debts this used to leave written down are PAID (2026-08-16)

    They were left here because neither was a side effect of this route, and both
    were closed once they had been measured rather than assumed:

    - **The community photo and track downloads** (`routes/spots.py`) answered
      the same bare 500 for a ghost — same shape, different frontier, since there
      the row is nobody's tenant and one of the two routes has no session at all.
      They now answer 404 with their own sentence and log `spot_photo_ghost` /
      `spot_track_ghost` with the same `store`.
    - **`delete`'s asymmetry** —silent on a laptop, `NotFound` on GCS— is gone:
      it is idempotent in both backends. The callers were read first and every
      one of them wanted that; three of them did not catch anything at all, so on
      GCS they turned a 204 into a 500 with the row already deleted. The
      reasoning is in `Storage.delete`.

      Those three (`spots.py::delete_track` and the two objects of
      `delete_photo`) got their `except` on 2026-08-17, which closes the OTHER
      half: idempotency removed the false failure, and only the handling removes
      the real one — an outage after the commit is still an outage, and the
      answer to it has to be the true 204 plus an orphan on the record.
    """
    doc = await get_tenant_owned_or_404(session, Document, principal.tenant_id, document_id)
    try:
        data = await _storage().get(doc.storage_key)
    except ObjetoAusente as exc:
        # ERROR and one line per visit: this is the same fact the worker's sweep
        # reports in bulk as `storage_ghosts_found` with `store="documents"`, seen
        # from the other side —somebody clicking download— which is how the first
        # one was ever found. Same field names and the same `store`, so a single
        # search finds the ones a visit found and the ones the sweep found. The
        # `document` is what makes it actionable: the key alone sends whoever
        # reads it hunting in a bucket for an object that is not there.
        log.error(
            "document_file_ghost",
            store="documents",
            document=str(document_id),
            key=doc.storage_key,
        )
        raise StoredFileMissing(
            refusal("stored_file.document_missing", principal.locale),
            code="stored_file.document_missing",
        ) from exc
    return Response(
        content=data,
        media_type=doc.content_type or "application/octet-stream",
        headers={"Content-Disposition": f'inline; filename="{doc.filename}"'},
    )


@router.delete("/{document_id}", status_code=204)
async def delete_document(
    document_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    doc = await get_tenant_owned_or_404(session, Document, principal.tenant_id, document_id)
    # An orphaned object is a tidiness problem; a row that will not delete is a
    # user-facing one. The row wins.
    with contextlib.suppress(Exception):
        await _storage().delete(doc.storage_key)
    await session.delete(doc)


class ExpiringDocument(BaseModel):
    id: uuid.UUID
    title: str
    kind: str
    expires_on: date
    days_left: int
    confirmed: bool
    # The shoot this expiry lands before, if any. This is the whole point: an
    # expiry is abstract until it collides with a job on the calendar.
    blocks_shoot_on: date | None = None


@router.get("/expiring", response_model=list[ExpiringDocument])
async def expiring(
    session: DbSession, principal: CurrentPrincipal, within_days: int = 60
) -> list[ExpiringDocument]:
    today = date.today()
    horizon = today + timedelta(days=within_days)
    docs = (
        (
            await session.execute(
                select(Document).where(
                    Document.tenant_id == principal.tenant_id,
                    Document.expires_on.is_not(None),
                    Document.expires_on <= horizon,
                )
            )
        )
        .scalars()
        .all()
    )
    shoots = (
        (
            await session.execute(
                select(Shoot.scheduled_date)
                .where(Shoot.tenant_id == principal.tenant_id, Shoot.scheduled_date >= today)
                .order_by(Shoot.scheduled_date)
            )
        )
        .scalars()
        .all()
    )

    out = []
    for d in docs:
        # The first upcoming shoot this document does NOT cover.
        clash = next((s for s in shoots if s > d.expires_on), None)
        out.append(
            ExpiringDocument(
                id=d.id,
                title=d.title,
                kind=d.kind,
                expires_on=d.expires_on,
                days_left=(d.expires_on - today).days,
                confirmed=d.confirmed,
                blocks_shoot_on=clash,
            )
        )
    return sorted(out, key=lambda x: x.expires_on)
