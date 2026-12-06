# SPDX-License-Identifier: AGPL-3.0-or-later
"""The people a shoot is flown with, and third-party operators (issue #114).

Two resources in one file because they answer the same question split in two:
**who is responsible for this flight**. One is people —pilots and observers—, the
other is the entity under whose registration number the flight goes out. See the
header of migration 0068 and ADR-030.

Four things here that are not visible in the SQL:

  - **The duplicate is refused by the INDEX, not by a check in Python.** The
    `UniqueViolation` is translated into a 409 with a sentence that says what to
    do. A prior query is not atomic and it will not be there the day this comes
    in through an import. Same discipline as `clients.py`.
  - **The document WARNS and never blocks** (`aerset_domain/identity.py`). A
    check digit says something does not add up, not WHAT does not add up, and
    whoever has the document in front of them knows more than the algorithm. The
    warning travels INSIDE the 200.
  - **Deleting a person is hard and the brake is explicit**, and here that weighs
    more than on a client: forcing it rewrites who was on a shoot. A 409 is
    answered with the count of their shoots, documents and repairs, and the ways
    out are different because they are different decisions — a paper is never
    touched, a shoot is rewritten and a fault only loses the name.
  - **Correcting is what stops the previous brake from becoming a dead end**
    (issue #211). With deletion blocked by a document and no editing, a typo in a
    name could not be fixed by any path. The correction **does not touch
    `user_id`** and does not rewrite history; the docstring of
    `update_crew_member` says what stays frozen and where.

## The papers of a ficha are COUNTED here and judged nowhere (wave 70)

`CrewMemberOut` grew `documents_expired`, `documents_unverified` and
`next_document_expiry_on`. The phone asked for them by name: `src/crew/model.ts`
had written down, in prose, that it could not paint a validity chip for a
person's competencies because «`competency_cert` and `training_accreditation` are
FREE TEXT with no expiry column anywhere in the contract», so the only date a
card could wear was the insurance's. These three read the dates that DO exist —
the ones on the `documents` filed in that person's name since 0068.

**They are counts and a date, and never a word about the person.** That is issue
**#223** applied where it bites hardest: «el producto ASESORA, jamás AFIRMA».
A field called `current: true` on a ficha would be this API saying somebody is in
order, which it cannot know — a studio can file four papers and be missing the
fifth nobody uploaded, and the API cannot see what is not there. Three numbers
and a date let a screen say «dos papeles caducados» and let the reader conclude;
`job_board.credential_sentence` refuses a verdict for exactly the same reason.

**Nothing is stored and there is no migration.** The answer changes with the
calendar, so a stored column would be wrong by the next morning with nothing
having written to it — the shape `app_refresh_spot_rating` exists to avoid in the
one place where the input really is a write.

## And they carry no plan quota, with an argument

`entitlements.py` says that what is free is the compliance core and what is paid
is «lo que hace crecer un negocio o lo que corre una factura por llamada». An
EVLOS observer is the first: without naming them the operation cannot be
communicated, and charging for being able to record them pushes towards not
recording them.

What settles the decision is that **the cap on the people who need access already
exists and is called `members`**. A ficha grants access to nothing — it has no
session, it does not see the studio, it consumes no seat —, so a quota here would
charge twice for the same thing under two names. The day these fichas become
collaborators with an account (issue #44), what applies is that cap, not a new
one.

## Who can (issue #186 audit)

**Any member.** Careful with the name: `crew_members` are FICHAS of the people a
shoot is flown with —pilots, observers, a third-party operator—, not accounts and
not memberships. Who comes in and out of the studio is decided in
`/studio/ajustes` over the `member` table, which Better Auth writes (issue #184).
Confusing the two is the only thing that can make this door look like an
administration one.

"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import NoReturn

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from aerset_api.auth import CurrentPrincipal
from aerset_api.deps import DbSession
from aerset_api.refusals import CrewConflict, OperatorConflict
from aerset_api.routes._helpers import get_tenant_owned_or_404
from aerset_api.routes.repairs import count_repairs_by_person, unlink_person
from aerset_domain.dossier import DocumentState, state_of
from aerset_domain.identity import check_document
from aerset_domain.language import Locale
from aerset_domain.messages import refusal
from aerset_domain.persistence.models import (
    CrewMember,
    Document,
    FlightOperator,
    Repair,
    ShootCrew,
)

router = APIRouter(tags=["crew"])

#: The column widths from 0068, written here because Pydantic is what answers.
#: Without them the string travels all the way to PostgreSQL and comes back as
#: `StringDataRightTruncationError`, i.e. a **500** — the bug
#: `test_portfolio_limits.py` pinned back in the day for the portfolio pieces.
NAME_MAX = 100
SURNAME_MAX = 100
DOC_TYPE_MAX = 8
DOC_MAX = 30
#: It got a cap while writing the correction path (issue #211): `province`
#: travelled without one, so a 200-character province reached PostgreSQL and came
#: back as `StringDataRightTruncationError`, i.e. a 500 on the screen that exists
#: to fix a typo. It is the same hole `test_portfolio_limits.py` pinned for the
#: portfolio pieces, in the one field of the ficha that had been left without a
#: `Field`.
PROVINCE_MAX = 100
PHONE_MAX = 30
EMAIL_MAX = 255
CERT_MAX = 120
LEGAL_NAME_MAX = 200
REGISTRATION_MAX = 60


def _raise_the_clash(exc: IntegrityError, locale: Locale, *, an_operator: bool) -> NoReturn:
    """Turn the index's own refusal into the sentence its reader can read.

    **It RAISES instead of returning the exception** (issue #226):
    `test_error_codes.py` discovers a refusal by walking `raise` statements, so an
    exception built here and thrown by the caller would be a keyed refusal that no
    sweep can see — and a sweep that cannot see something will not notice the day
    it loses its key. The map of index name to sentence went with it: what
    identifies a refusal is its code, never its Spanish prose.

    `an_operator` is the caller's surface and it only decides the LAST branch —
    the clash we do not recognise, which is the only one both paths can reach.
    Both families exist on purpose: a crew member is a person and an operator is
    the registration a flight went out under, and a shared «no se ha podido
    guardar» would put them under one key.
    """
    detail = str(getattr(exc, "orig", exc))
    if "ux_crew_members_tenant_doc" in detail:
        raise CrewConflict(
            refusal("crew.duplicate_document", locale), code="crew.duplicate_document"
        ) from exc
    if "ux_crew_members_tenant_user" in detail:
        raise CrewConflict(
            refusal("crew.account_already_has_a_card", locale),
            code="crew.account_already_has_a_card",
        ) from exc
    if "ux_flight_operators_tenant_registro" in detail:
        raise OperatorConflict(
            refusal("operator.duplicate_registration", locale),
            code="operator.duplicate_registration",
        ) from exc
    # A clash we do not recognise is not dressed up as a duplicate.
    if an_operator:
        raise OperatorConflict(refusal("operator.clash", locale), code="operator.clash") from exc
    raise CrewConflict(refusal("crew.clash", locale), code="crew.clash") from exc


class WarningOut(BaseModel):
    """A datum that looks wrong, and what to look at. **It never prevents
    saving** — it comes out inside the 200 of the `POST`/`PATCH` that has just
    saved that very datum. See `identity.py` and `TenantOut.operator_warnings`.

    WIRE SEAM (issue #222): the class NAME travels to English; the two KEYS do
    not. They are the same two `OperatorWarningOut` publishes in `tenant.py`,
    behind the domain's `Advisory.field`/`.message`, and that seam is already
    written down in `CLAUDE.md` with its reason. Moving just one would leave the
    same fact under two names across two studio screens —`/studio/tripulacion`
    and `/studio/mir`—, which is worse than leaving both in Spanish: it is
    migration 0097's lesson.
    """

    campo: str
    mensaje: str


# ────────────────────────────────────────────────────────────────── people ──


class CrewMemberBase(BaseModel):
    """The MIR's `pil_*` block, field by field. What a filing asks for is stored
    and nothing else.

    **`user_id` is not here on purpose**, and that absence is what keeps out of
    the correction path (`CrewMemberIn`) a datum that does not belong to the
    Ministry's form: it is the account this person signs in with, if they have
    one. It is declared **only by the output**, which has to be able to say
    whether the ficha is linked — **no request body sets it** (issue #211
    audit, wave 51): see `create_crew_member` for why the creation path stopped
    accepting it and what setting it will look like when #44 arrives.
    """

    first_name: str
    first_surname: str | None = None
    second_surname: str | None = None
    doc_type: str | None = None
    doc_number: str | None = None
    province: str | None = None
    phone: str | None = None
    email: str | None = None
    competency_cert: str | None = None
    training_accreditation: str | None = None
    insurance_policy: str | None = None
    insurer: str | None = None
    insurance_valid_until: date | None = None
    notes: str | None = None


class CrewMemberIn(CrewMemberBase):
    """What is ACCEPTED when correcting a ficha. Strict, and only in this direction.

    `CrewMemberOut` does not inherit from here on purpose: inheriting is how a
    new constraint ended up re-validating rows already stored and taking down a
    tenant's whole portfolio over one old thumbnail. A new rule applies to what
    comes in, never to what is already written.
    """

    first_name: str = Field(min_length=1, max_length=NAME_MAX)
    first_surname: str | None = Field(default=None, max_length=SURNAME_MAX)
    second_surname: str | None = Field(default=None, max_length=SURNAME_MAX)
    doc_type: str | None = Field(default=None, max_length=DOC_TYPE_MAX)
    doc_number: str | None = Field(default=None, max_length=DOC_MAX)
    province: str | None = Field(default=None, max_length=PROVINCE_MAX)
    phone: str | None = Field(default=None, max_length=PHONE_MAX)
    email: str | None = Field(default=None, max_length=EMAIL_MAX)
    competency_cert: str | None = Field(default=None, max_length=CERT_MAX)
    training_accreditation: str | None = Field(default=None, max_length=CERT_MAX)
    insurance_policy: str | None = Field(default=None, max_length=CERT_MAX)
    insurer: str | None = Field(default=None, max_length=CERT_MAX)


class CrewMemberOut(CrewMemberBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    #: This person's account, if they have one. It goes out so the screen can say
    #: «con cuenta» and so it can be seen that the correction does not move it.
    user_id: str | None = None
    created_at: datetime
    updated_at: datetime
    #: First name and surnames already joined. Computed on the server because the
    #: paper, the screen and the MIR payload all have to write it the same way.
    display_name: str = ""
    #: How many shoots they are assigned to. It is what to look at before
    #: deleting.
    shoot_count: int = 0
    #: How many documents are filed in their name. The same, and more serious:
    #: they are personal data of theirs.
    document_count: int = 0
    #: Of those, how many had a date and it has already gone by (wave **70**).
    #:
    #: **Derived on every read and stored nowhere**, because the answer changes
    #: with the calendar and not with a write: a row that said «vigente» would be
    #: wrong the next morning and nothing would have edited it.
    documents_expired: int = 0
    #: Of those, how many carry NO expiry date at all.
    #:
    #: It is a third number and not a silence folded into either of the other
    #: two, because `DocumentState.UNVERIFIED` is neither: a paper nobody has
    #: dated is not a paper that lasts for ever, and it is not an expired one.
    #: Whoever paints these three has to be able to tell «no consta» from «ya no
    #: vale», and one number could not.
    documents_unverified: int = 0
    #: The nearest expiry still ahead, or `None` when nothing is dated ahead.
    #:
    #: **`None` means two things a reader has to tell apart** and the two other
    #: counters are what tell them: nothing is filed at all
    #: (`document_count == 0`), or everything filed is undated or already gone.
    next_document_expiry_on: date | None = None
    #: How many repairs are recorded as done by this person (issue #113). It
    #: travels for the same reason as the other two: the delete screen has to be
    #: able to say what hangs off them BEFORE the API answers 409. Without this
    #: number the confirmation would say «no hay nada colgando de ella» in front
    #: of a brake.
    repair_count: int = 0
    warnings: list[WarningOut] = []


def _person_warnings(row: CrewMember) -> list[WarningOut]:
    """The only thing with an algorithm is the document. The email and the phone
    are looked at by `identity.py` for the operator; here only the document is
    kept, which is the one the Ministry cross-checks."""
    message = check_document(row.doc_type, row.doc_number)
    return [WarningOut(campo="doc_number", mensaje=message)] if message else []


@dataclass
class _Papers:
    """One person's filed documents, already counted by state.

    A mutable dataclass and not a tuple because it is filled row by row as the
    single document query is walked, and because naming the four numbers here is
    what stops the loop below reading `papers[2]`.
    """

    total: int = 0
    expired: int = 0
    unverified: int = 0
    next_expiry: date | None = None


def _papers_by_person(
    rows: Iterable[tuple[uuid.UUID | None, date | None]], today: date
) -> dict[uuid.UUID, _Papers]:
    """Fold `(crew_member_id, expires_on)` into the four numbers a card wears.

    **The verdict is `dossier.state_of` and is not re-implemented here** (wave
    70). Three lines comparing a date against `today` would have been shorter and
    would have been a second copy of the rule the cover page of every dossier
    already applies — and the day the boundary at `==` moved, the phone would
    have called expired a paper the dossier still lets into a shoot.

    **The reference day is TODAY and the dossier's is the SHOOT DATE**, which is
    the difference to read rather than to file away as an inconsistency: a roster
    is a list of people and has no flight to ask about, so «hoy» is the only
    honest question it can put. A card that said «vigente» off a roster would be
    saying it about no particular day, and the screen that DOES know the day —the
    shoot's dossier— goes on asking its own.
    """
    out: dict[uuid.UUID, _Papers] = {}
    for crew_member_id, expires_on in rows:
        if crew_member_id is None:  # pragma: no cover - the WHERE excludes them
            continue
        papers = out.setdefault(crew_member_id, _Papers())
        papers.total += 1
        match state_of(expires_on, today):
            case DocumentState.EXPIRED:
                papers.expired += 1
            case DocumentState.UNVERIFIED:
                papers.unverified += 1
            case DocumentState.VALID:
                assert expires_on is not None  # `UNVERIFIED` is the `None` branch
                if papers.next_expiry is None or expires_on < papers.next_expiry:
                    papers.next_expiry = expires_on
    return out


async def _crew_out(
    session: DbSession, tenant_id: str, rows: list[CrewMember]
) -> list[CrewMemberOut]:
    """Add the counters with THREE queries, not with three per row.

    **The document query reads ROWS and no longer `count(*)`** (wave 70): the
    same one query now answers `document_count` and the three expiry numbers,
    because a second query that counted the expired ones would be a second
    statement over the same handful of rows. A ficha holds papers in single
    figures — this is not the shape where a projection is expensive.
    """
    if not rows:
        return []
    ids = [r.id for r in rows]
    shoot_counts = dict(
        (
            await session.execute(
                select(ShootCrew.crew_member_id, func.count())
                .where(ShootCrew.tenant_id == tenant_id, ShootCrew.crew_member_id.in_(ids))
                .group_by(ShootCrew.crew_member_id)
            )
        ).all()
    )
    papers = _papers_by_person(
        (
            await session.execute(
                select(Document.crew_member_id, Document.expires_on).where(
                    Document.tenant_id == tenant_id, Document.crew_member_id.in_(ids)
                )
            )
        ).all(),
        # One `today` for the whole answer. Reading the clock per row would let a
        # list served across midnight call two papers with the same date two
        # different things.
        date.today(),
    )
    averias = dict(
        (
            await session.execute(
                select(Repair.crew_member_id, func.count())
                .where(Repair.tenant_id == tenant_id, Repair.crew_member_id.in_(ids))
                .group_by(Repair.crew_member_id)
            )
        ).all()
    )
    out = []
    for row in rows:
        item = CrewMemberOut.model_validate(row)
        item.display_name = row.display_name
        item.shoot_count = shoot_counts.get(row.id, 0)
        suyos = papers.get(row.id, _Papers())
        item.document_count = suyos.total
        item.documents_expired = suyos.expired
        item.documents_unverified = suyos.unverified
        item.next_document_expiry_on = suyos.next_expiry
        item.repair_count = averias.get(row.id, 0)
        item.warnings = _person_warnings(row)
        out.append(item)
    return out


@router.get("/crew", response_model=list[CrewMemberOut])
async def list_crew(session: DbSession, principal: CurrentPrincipal) -> list[CrewMemberOut]:
    rows = (
        (
            await session.execute(
                select(CrewMember)
                .where(CrewMember.tenant_id == principal.tenant_id)
                .order_by(func.lower(CrewMember.first_surname), func.lower(CrewMember.first_name))
            )
        )
        .scalars()
        .all()
    )
    return await _crew_out(session, principal.tenant_id, list(rows))


@router.post("/crew", response_model=CrewMemberOut, status_code=201)
async def create_crew_member(
    body: CrewMemberIn, session: DbSession, principal: CurrentPrincipal
) -> CrewMemberOut:
    """Create a ficha. It takes `CrewMemberIn`, so **it cannot set `user_id`**.

    ## Why the account link was taken out of creation (issue #211 audit, wave 51)

    The PATCH was already blinded to `user_id` (#211): linking a ficha to an
    account is «another act, with a consequence of its own» — 0068's
    `ux_crew_members_tenant_user` says «una cuenta, una ficha», so that column
    decides whose somebody's documents are. Creation, though, still descended
    from a body that carried `user_id` and wrote it straight through, and it
    validated **nothing**: not that the id was a real account, and above all not
    that it belonged to a member of THIS tenant. The `user.id` FK is simple
    (0068), so a member of studio A could mint a ficha claiming to be any
    account in the system, another tenant's included.

    Measured before choosing the direction: **nothing in the product READS a
    ficha's `user_id` for a decision** — it travels out of `CrewMemberOut` only
    so the screen can print «con cuenta», the web create form does not send it,
    and `seed.py` does not set it. The account-linking feature it exists for is
    #44, which does not ship yet. So this is the custom-domain shape: a field
    that is written and never read, with no feature behind it and a latent
    frontier hole inside it. The fix is to retire the write, not to fake a
    validation for a feature nobody has built — when #44 arrives it adds a
    deliberate link/unlink path that checks membership, exactly as the docstring
    of `update_crew_member` says that act has to.

    `CrewMemberIn` ignores unknown fields (Pydantic's default), so a `user_id`
    left in the body by an old client is dropped rather than 422'd — the same
    silent, harmless treatment the PATCH already gives it. Pinned by
    `test_crew_edit.py::TestCreatingAFicha`.
    """
    row = CrewMember(
        tenant_id=principal.tenant_id, created_by=principal.user_id, **body.model_dump()
    )
    session.add(row)
    try:
        await session.flush()
    except IntegrityError as exc:
        _raise_the_clash(exc, principal.locale, an_operator=False)
    return (await _crew_out(session, principal.tenant_id, [row]))[0]


@router.get("/crew/{member_id}", response_model=CrewMemberOut)
async def get_crew_member(
    member_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> CrewMemberOut:
    row = await get_tenant_owned_or_404(session, CrewMember, principal.tenant_id, member_id)
    return (await _crew_out(session, principal.tenant_id, [row]))[0]


@router.patch("/crew/{member_id}", response_model=CrewMemberOut)
async def update_crew_member(
    member_id: uuid.UUID,
    body: CrewMemberIn,
    session: DbSession,
    principal: CurrentPrincipal,
) -> CrewMemberOut:
    """Correct the ficha, which is the only thing that fixes a typo (issue #211).

    Without this route reaching a screen, a ficha was one-way: the only exit from
    a mistyped phone number was deleting and creating again, and deleting is
    blocked the moment that person has a document filed. That is, a typo in a
    pilot's name was SEALED — and that name is printed in the dossier that gets
    shown to an authority.

    **`user_id` is not touched here, and that is why it is not in
    `CrewMemberIn`.** Linking a ficha to an account and unlinking it are another
    act, with a consequence of their own: 0068's `ux_crew_members_tenant_user`
    index says «una cuenta, una ficha», so moving that field decides whose
    somebody's documents are. And it was not a theoretical omission: the form
    does not send that field, `model_dump()` would have brought it in as `None`
    and **correcting the province would have unlinked the account in silence**.

    **The document warns and never blocks** (`aerset_domain/identity.py`): the
    warning travels inside the 200 of this very response. A validation that
    rejected would stop the rest of the ficha from being corrected because of the
    field that was being corrected, which is the exact shape of the dead end this
    closes.

    ## What this edit does NOT rewrite

    **Nothing hangs off this row by COPY.** `shoot_crew`, `documents`, `repairs`
    and the flight log point at `crew_members.id` —never at a transcribed name—,
    so correcting the NAME is legitimate: the person is the same one and what is
    corrected is how it is spelled. Everything painted from now on says the good
    name, **the dossier included**: it is composed by
    `routes/shoots.py::shoot_dossier` reading these rows at the moment it is
    generated, not from a stored snapshot.

    **The only thing that stays FROZEN is an already generated dossier**, and it
    is two things:

      - **The PDF somebody downloaded, showed or sent.** It is a file in a third
        party's hands and it cannot be recovered. It is exactly what the deletion
        below already says, and it does not change because the change is a typo
        rather than an erasure.
      - **The bucket's ephemeral copy** (`{tenant}/dossier/{uuid}.pdf`, see
        `storage.KIND_DOSSIER`), which keeps the old name until the worker's
        sweep takes it away at 24 h. Today **no route serves it** —it has no row,
        and the document download goes through `documents.storage_key`— so it
        cannot show the old name to anybody again.

    **Dossiers do not regenerate themselves, and that is decided**: silently
    reissuing a document that has already been handed over is changing what
    somebody is holding. Whoever corrects a name and needs the good paper presses
    «Dossier» on the shoot again, which is an act of a person.
    """
    row = await get_tenant_owned_or_404(session, CrewMember, principal.tenant_id, member_id)
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    try:
        await session.flush()
    except IntegrityError as exc:
        _raise_the_clash(exc, principal.locale, an_operator=False)
    return (await _crew_out(session, principal.tenant_id, [row]))[0]


@router.delete("/crew/{member_id}", status_code=204)
async def delete_crew_member(
    member_id: uuid.UUID,
    session: DbSession,
    principal: CurrentPrincipal,
    unlink: bool = False,
) -> None:
    """HARD delete, with two brakes and neither of them automatic.

    The repository's precedent is the hard delete (`app_delete_account()`, 0039)
    and there is no wastebasket on any studio screen. What is NOT inherited is
    what happens to whatever hangs off it, and here that is two different things:

      - **Their documents.** Always refused, and `unlink` does not touch them.
        They are that person's personal data: deleting them is an act on files
        and it is done one at a time, looking at them. A `CASCADE` would have left
        the object in the bucket —the worker's sweep only collects ephemerals—
        and a `SET NULL` would have left the PDF of their ID card filed with no
        owner, which is exactly what cannot be done with a third party's datum.
      - **Their shoots.** Refused by default saying how many there are, and with
        `unlink=true` they are removed from all of them and the ficha is deleted.
        That **rewrites who was there**, and it is precisely what somebody
        exercising their right to erasure asks for: that is why the exit exists
        and why it is an explicit act. What it does not reach is an already
        generated dossier — that is a PDF in somebody's hands and it cannot be
        recovered.
      - **Their repairs** (issue #113). Refused by default just like the shoots,
        and with `unlink=true` they are UNLINKED: the fault stays —it happened,
        and the report belongs to the tenant— and it comes to be recorded as the
        operator's. What is erased is whose the name was, which is exactly what
        erasing a personal datum means; deleting an aircraft's fault history
        because a person leaves would be something else entirely.
    """
    row = await get_tenant_owned_or_404(session, CrewMember, principal.tenant_id, member_id)
    documents = (
        await session.execute(
            select(func.count())
            .select_from(Document)
            .where(Document.tenant_id == principal.tenant_id, Document.crew_member_id == member_id)
        )
    ).scalar_one()
    # Two codes and two `raise`s wherever a count is inside the sentence: Spanish
    # agrees the noun AND the participle with the number, so one template can only
    # be right for one of the two — and the key has to be a literal at the raise
    # site, so choosing it into a variable is not available either.
    if documents == 1:
        raise CrewConflict(
            refusal(
                "crew.has_documents_one",
                principal.locale,
                name=row.display_name,
                count=documents,
            ),
            code="crew.has_documents_one",
        )
    if documents:
        raise CrewConflict(
            refusal(
                "crew.has_documents_many",
                principal.locale,
                name=row.display_name,
                count=documents,
            ),
            code="crew.has_documents_many",
        )
    repairs = await count_repairs_by_person(session, principal.tenant_id, member_id)
    if repairs and not unlink:
        if repairs == 1:
            raise CrewConflict(
                refusal(
                    "crew.did_repairs_one",
                    principal.locale,
                    name=row.display_name,
                    count=repairs,
                ),
                code="crew.did_repairs_one",
            )
        raise CrewConflict(
            refusal(
                "crew.did_repairs_many", principal.locale, name=row.display_name, count=repairs
            ),
            code="crew.did_repairs_many",
        )
    shoots = (
        await session.execute(
            select(func.count())
            .select_from(ShootCrew)
            .where(
                ShootCrew.tenant_id == principal.tenant_id, ShootCrew.crew_member_id == member_id
            )
        )
    ).scalar_one()
    if shoots and not unlink:
        if shoots == 1:
            raise CrewConflict(
                refusal(
                    "crew.assigned_to_shoots_one",
                    principal.locale,
                    name=row.display_name,
                    count=shoots,
                ),
                code="crew.assigned_to_shoots_one",
            )
        raise CrewConflict(
            refusal(
                "crew.assigned_to_shoots_many",
                principal.locale,
                name=row.display_name,
                count=shoots,
            ),
            code="crew.assigned_to_shoots_many",
        )
    for assignment in (
        (
            await session.execute(
                select(ShootCrew).where(
                    ShootCrew.tenant_id == principal.tenant_id,
                    ShootCrew.crew_member_id == member_id,
                )
            )
        )
        .scalars()
        .all()
    ):
        await session.delete(assignment)
    # Their repairs are NOT deleted: the fault happened and its report belongs to
    # the tenant. What is erased is WHOSE the name was, so the reference is
    # unlinked and the repair comes to be recorded as the operator's. It goes
    # before the `DELETE` because the FK is `NO ACTION` — the other way round this
    # would be an `IntegrityError`.
    await unlink_person(session, principal.tenant_id, member_id)
    await session.flush()
    await session.delete(row)


# ─────────────────────────────────────────────── third-party operators ──


class FlightOperatorBase(BaseModel):
    legal_name: str
    doc_type: str | None = None
    doc_number: str | None = None
    registration_number: str | None = None
    address: str | None = None
    province: str | None = None
    city: str | None = None
    postal_code: str | None = None
    phone: str | None = None
    notes: str | None = None


class FlightOperatorIn(FlightOperatorBase):
    legal_name: str = Field(min_length=1, max_length=LEGAL_NAME_MAX)
    doc_type: str | None = Field(default=None, max_length=DOC_TYPE_MAX)
    doc_number: str | None = Field(default=None, max_length=DOC_MAX)
    registration_number: str | None = Field(default=None, max_length=REGISTRATION_MAX)
    phone: str | None = Field(default=None, max_length=PHONE_MAX)


class FlightOperatorOut(FlightOperatorBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    warnings: list[WarningOut] = []


def _operator_warnings(row: FlightOperator) -> list[WarningOut]:
    message = check_document(row.doc_type, row.doc_number)
    return [WarningOut(campo="doc_number", mensaje=message)] if message else []
    # The registration number is NOT checked, and the reasoning is in
    # `identity.py`: the check digit exists but it is computed over a
    # verification code the operator does not publish, and with an algorithm the
    # two sources consulted do not publish either. Inventing it would reject
    # legitimate numbers.


def _operator_out(row: FlightOperator) -> FlightOperatorOut:
    item = FlightOperatorOut.model_validate(row)
    item.warnings = _operator_warnings(row)
    return item


@router.get("/flight-operators", response_model=list[FlightOperatorOut])
async def list_operators(
    session: DbSession, principal: CurrentPrincipal
) -> list[FlightOperatorOut]:
    rows = (
        (
            await session.execute(
                select(FlightOperator)
                .where(FlightOperator.tenant_id == principal.tenant_id)
                .order_by(func.lower(FlightOperator.legal_name))
            )
        )
        .scalars()
        .all()
    )
    return [_operator_out(r) for r in rows]


@router.post("/flight-operators", response_model=FlightOperatorOut, status_code=201)
async def create_operator(
    body: FlightOperatorIn, session: DbSession, principal: CurrentPrincipal
) -> FlightOperatorOut:
    row = FlightOperator(
        tenant_id=principal.tenant_id, created_by=principal.user_id, **body.model_dump()
    )
    session.add(row)
    try:
        await session.flush()
    except IntegrityError as exc:
        _raise_the_clash(exc, principal.locale, an_operator=True)
    return _operator_out(row)


@router.patch("/flight-operators/{operator_id}", response_model=FlightOperatorOut)
async def update_operator(
    operator_id: uuid.UUID,
    body: FlightOperatorIn,
    session: DbSession,
    principal: CurrentPrincipal,
) -> FlightOperatorOut:
    row = await get_tenant_owned_or_404(session, FlightOperator, principal.tenant_id, operator_id)
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    try:
        await session.flush()
    except IntegrityError as exc:
        _raise_the_clash(exc, principal.locale, an_operator=True)
    return _operator_out(row)


@router.delete("/flight-operators/{operator_id}", status_code=204)
async def delete_operator(
    operator_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    """An operator with shoots hanging off it is not deleted: that shoot's
    dossier has to be able to keep saying under whom it was flown. The database
    forbids it (`fk_shoots_operator`, `NO ACTION`); this is the explanation of
    the brake.

    **There is no `unlink`, and the absence is the decision.** Unlinking it would
    leave the shoot saying it flew under the account holder, which is false and
    which on top of that changes who answers to the authority. The way out is
    changing the shoot's operator by hand, with somebody watching.
    """
    from aerset_domain.persistence.models import Shoot

    row = await get_tenant_owned_or_404(session, FlightOperator, principal.tenant_id, operator_id)
    how_many = (
        await session.execute(
            select(func.count())
            .select_from(Shoot)
            .where(Shoot.tenant_id == principal.tenant_id, Shoot.operator_id == operator_id)
        )
    ).scalar_one()
    if how_many == 1:
        raise OperatorConflict(
            refusal(
                "operator.declared_in_shoots_one",
                principal.locale,
                name=row.legal_name,
                count=how_many,
            ),
            code="operator.declared_in_shoots_one",
        )
    if how_many:
        raise OperatorConflict(
            refusal(
                "operator.declared_in_shoots_many",
                principal.locale,
                name=row.legal_name,
                count=how_many,
            ),
            code="operator.declared_in_shoots_many",
        )
    await session.delete(row)
