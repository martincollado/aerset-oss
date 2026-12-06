# SPDX-License-Identifier: AGPL-3.0-or-later
"""The community job board: publish, apply, decide (issue #231, F1).

The policy is `aerset_domain/job_board.py` and the frontier is migration 0093.
What lives here is the traffic between the two, and three properties of it that
are not visible in any single route:

## Everything goes through `set_user_context`, and forgetting it is silent

These tables key their RLS off `app.user_id` as much as off `app.tenant_id`, and
the tenancy middleware sets only the second one (`auth.py::current_principal`
calls `set_tenant_context` and nothing else). A route of this board that forgets
the line sees **zero postings on the board** — the read policy asks for
`app_current_user() IS NOT NULL` — and has its `INSERT`s rejected by the policy
with a message that looks nothing like the cause. It is measured from both sides
in `test_job_board_rls.py`.

## «Does not exist» and «is not yours» are the SAME answer here

404 in both cases, which is the criterion of the invitation of #60 and of the
domain conflict of #156: distinguishing them turns the endpoint into an oracle
for enumerating other studios' postings and other people's applications. The
exception this repository does allow — a shared assistant conversation, #197,
where 403 is right because the thing is already on the reader's screen — does not
apply: nothing here is visible-and-somebody-else's.

## The verdict of the permit engine never comes out through this door

A posting says what the OFFERER asks for (`required_slots`), never what the norm
demands, and the candidate's projection describes an ARCHIVE — «tiene archivado
un documento en la ranura X que declara caducar el …» — and never judges it.
Writing «cumple» or «está en regla» here is asserting the legality of a third
party's flight, which is rule #223 in its most expensive form, and
`test_no_promises.py` catches the enumerated shapes of it.

## Who can (issue #186 audit)

**Any member**, and in both directions. Publishing a posting is the studio's
work, like creating a shoot or uploading a document: it does not touch money, it
does not touch identity and it opens no door — the door is opened by the PLAN,
in `enforce_job_posting`, which is a plan check and not a paperwork one. Closing
it behind `RequireAdmin` would shut out precisely the pilot who knows what their
shoot needs, and the decision of who gets accepted would still be the studio's
anyway, because the frontier is the tenant.

Applying and withdrawing belong to the PERSON (`app_current_user()`), so an
administrator cannot apply on anybody's behalf nor withdraw a colleague's
application — not because a guard forbids it, but because the policy does not
match. It is the same shape as `spots` and as the two one-click questions.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import replace
from datetime import date, datetime
from typing import NoReturn

import structlog
from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.auth import CurrentPrincipal, Principal
from aerset_api.community.context import set_user_context
from aerset_api.deps import DbSession
from aerset_api.refusals import JobBoardConflict, JobBoardForbidden, JobBoardNotFound
from aerset_api.tenancy import enforce_job_posting
from aerset_domain.job_board import (
    CANDIDATE_EVENTS,
    OFFERER_EVENTS,
    POSTING_PUBLIC_FACTS,
    REVEAL_IS_NOT_REVERSIBLE,
    ApplicationState,
    EventKind,
    InvalidJobBoard,
    PostingStatus,
    Provenance,
    check_alert_operation_types,
    check_alert_regions,
    check_environment,
    check_min_notice_days,
    check_operated_by,
    check_operation_type,
    check_region,
    consent_sentence,
    credential_sentence,
    declared_hours_text,
    expiry_for,
    parse_slot,
    posting_facts,
    provenance_of,
    slot_key,
    slot_label,
    state_of,
)
from aerset_domain.job_match import (
    AlertCriteria,
    OfferFacts,
    match_offer,
    matching_offers,
    reason_sentences,
)
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import refusal

router = APIRouter(prefix="/bolsa", tags=["bolsa"])
log = structlog.get_logger()


# ---------------------------------------------------------------------------
# What travels
# ---------------------------------------------------------------------------


class PostingIn(BaseModel):
    """The copy of the shoot, field by field and CHOSEN, never derived.

    There is no `lat`, no `lon` and no place name, and there is no start or end
    time: the snapshot is born without them (owner decisions 1 and 2), so no
    route can leak one and no refactor can forget to hide one.
    """

    source_shoot_id: uuid.UUID | None = None
    flight_date: date
    #: The WORKLOAD as a summary. «Trabajo de X horas», never a calendar.
    work_hours: int | None = Field(default=None, gt=0, le=24 * 30)
    at_night: bool = False
    operation_type: str | None = None
    max_height_m: int | None = Field(default=None, gt=0, le=10_000)
    #: The zone: an autonomous community and nothing narrower.
    region: str
    environment: str | None = None
    required_slots: list[str] = Field(default_factory=list)
    operated_by: str
    description: str | None = Field(default=None, max_length=4_000)
    #: May only bring the expiry FORWARD. See `job_board.expiry_for`.
    expires_on: date | None = None


class PostingOut(BaseModel):
    id: uuid.UUID
    status: str
    flight_date: date
    work_hours: int | None
    at_night: bool
    operation_type: str | None
    max_height_m: int | None
    region: str
    environment: str | None
    required_slots: list[str]
    #: The Spanish names of the slots, so no screen writes a second table of them.
    required_labels: list[str]
    operated_by: str
    description: str | None
    published_at: datetime | None
    closed_at: datetime | None
    expires_on: date | None
    created_at: datetime
    #: How many people applied. Only served to the offering studio.
    applications: int | None = None
    #: The shoot this was copied from, and **only to the offering studio**.
    #:
    #: It is a TRACE and not a link — there is no foreign key, because the advert
    #: outlives the shoot on purpose — and it is what lets the offerer's screen
    #: prefill the reveal from the shoot it came from instead of asking them to
    #: retype a point they already have.
    #:
    #: It rides on the same rule as `applications`: it is filled in by
    #: `list_own_postings` and left `None` by the board and by the offer page. A
    #: candidate would learn nothing from it —`shoots` is another tenant's and
    #: the policy hides it— but it is an internal identifier, and the dossier
    #: files those under «nunca» for a reason that does not depend on how much a
    #: given one leaks today.
    source_shoot_id: uuid.UUID | None = None


class ProjectionSlot(BaseModel):
    slot: str
    #: The slot's name in the READER's language. The screens print their own
    #: vocabulary (`lib/job-board.ts::slotLabel`) and ignore this one, which is
    #: the decision F2 wrote down; it travels localised anyway so that it agrees
    #: with the sentence beside it rather than contradicting it in one language.
    label: str
    present: bool
    expires_on: date | None
    provenance: str | None
    #: The sentence that is printed. Describes an archive, never judges it.
    #:
    #: **Composed for whoever is READING, not for whoever wrote the row.** The
    #: frozen `profile` keeps the FACTS and a default-language sentence; this one
    #: is written again from those facts every time an application is served, so
    #: an English studio reads in English what a Spanish candidate has on file.
    #: One redaction, two languages — the shape `expiry_sentence` already has.
    sentence: str


class Projection(BaseModel):
    """Exactly what is going to be copied, with the consent sentence underneath.

    This IS the opt-in: there is no checkbox, the consent is the sending with the
    content in front (dossier §2.5, and the decision of the contact page #216).
    """

    display_name: str
    credentials: list[ProjectionSlot]
    declared_hours: str | None
    consent_text: str


class ApplicationIn(BaseModel):
    message: str | None = Field(default=None, max_length=2_000)


class ApplicationOut(BaseModel):
    id: uuid.UUID
    posting_id: uuid.UUID
    state: str
    created_at: datetime
    message: str | None = None
    #: The frozen snapshot. Served to both sides: the candidate has to be able to
    #: see what they sent.
    profile: dict = Field(default_factory=dict)
    #: The ADVERT's public facts, frozen the day this was sent (migration 0104).
    #:
    #: **`None` is a fact and not a hole**: it means this row was written before
    #: 0104 existed, and the migration deliberately invents nothing for it (rule
    #: 0066 — what is stored is not reclassified). The screen keeps saying «este
    #: anuncio ya no está publicado» for those, which is exactly what it said
    #: before, and prints the frozen facts for every row written since.
    #:
    #: What is in it is `job_board.POSTING_PUBLIC_FACTS`, which is the fields of a
    #: board card and not one more: nothing of the private snapshot, and not
    #: `source_shoot_id`. 0104's `CHECK` is what makes that true of rows.
    posting_facts: dict | None = None
    #: What was revealed on accepting, and only to the two sides. Empty until
    #: then, and empty again ninety days later (owner decision 4).
    revealed: dict = Field(default_factory=dict)
    #: `true` once retention emptied the reveal, which is a different fact from
    #: «there was nothing to reveal».
    reveal_purged: bool = False


class RevealIn(BaseModel):
    """What the offerer decides to hand over, composed by their screen.

    **The product does not decide what is revealed.** The offerer chooses and
    their screen shows the whole of it before the button — the same shape as the
    applying screen showing the projection. The function only guarantees that the
    reveal and the acceptance are one fact.
    """

    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    place_name: str | None = Field(default=None, max_length=200)
    access_notes: str | None = Field(default=None, max_length=2_000)
    #: The exact schedule, which is the half the posting deliberately never
    #: carried (owner decision 2).
    start_time: str | None = Field(default=None, max_length=8)
    end_time: str | None = Field(default=None, max_length=8)
    contact_name: str | None = Field(default=None, max_length=200)
    contact_email: str | None = Field(default=None, max_length=320)
    contact_phone: str | None = Field(default=None, max_length=40)
    note: str | None = Field(default=None, max_length=2_000)


class Preferences(BaseModel):
    """What of themselves a candidate lets an application carry. Born switched off."""

    share_credentials: bool = False
    share_declared_hours: bool = False
    declared_hours: str | None = None


class Notice(BaseModel):
    """A sentence the screen prints before an irreversible act."""

    notice: str


class AlertPrefs(BaseModel):
    """What offers a PERSON asks to be told about. Born switched off (#231, F3).

    Both flags off by default: `active` off means the sweep skips this person,
    `email_channel` off means the bell fills but no mail goes out. Empty criteria
    arrays mean «all of them» — «I did not narrow by region» and «I picked all
    nineteen» are one intent.
    """

    active: bool = False
    email_channel: bool = False
    regions: list[str] = Field(default_factory=list)
    operation_types: list[str] = Field(default_factory=list)
    include_night: bool = True
    #: **No `ge=0` here, and the absence is the decision.** A bound on the model
    #: is checked by FastAPI BEFORE the route runs, so it answered «Input should
    #: be greater than or equal to 0» — Pydantic's own English, on a screen served
    #: in the reader's language — and it made `check_min_notice_days` dead code,
    #: with the keyed, translated refusal it raises
    #: (`job_board.negative_min_notice`) unreachable. Measured in the browser on
    #: 2026-09-09. The door is the domain's, which is where every other criterion
    #: of this body is already refused.
    min_notice_days: int | None = None


class AlertMatches(BaseModel):
    """What would reach this person TODAY with the criteria they have saved.

    The preview of the preferences screen (#231, F3). An opt-in switch with no
    preview asks somebody to guess whether they have just silenced themselves or
    subscribed to everything, and the honest answer is a count of the board as it
    stands right now.

    `active` travels beside the count because the two answer different questions:
    «cuántas encajan» and «te van a llegar». A count under a switched-off alert
    is exactly what somebody needs to see before turning it on.
    """

    active: bool
    #: How many currently-published adverts these criteria let through. Capped by
    #: `scanned` — see the route.
    count: int
    #: How many adverts were looked at. When it equals the cap the count is a
    #: floor and the screen says so, rather than printing a number that quietly
    #: stopped growing.
    scanned: int
    #: The cap itself, so the screen does not carry a second copy of it.
    limit: int
    postings: list[PostingOut] = Field(default_factory=list)


class AlertReason(BaseModel):
    """Why THIS advert would reach this person, or why it would not.

    A bell that says *what* and never *why* is a bell people mute: the first
    useless notice is indistinguishable from the first useful one, and by the
    third nobody opens either.

    Every sentence restates a criterion this person wrote and a fact the advert
    published (`messages.JOB_MATCH`), and never a word about whether that flight
    is legal or theirs to fly — the bell is the surface where a verdict about a
    third party would be believed most easily (#223).
    """

    active: bool
    matched: bool
    reasons: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Shared reads
# ---------------------------------------------------------------------------


#: Both contexts, always, and in one place so no route can half-set them.
#:
#: The tenant is already bound by the tenancy middleware; what is missing is the
#: author, and its absence is SILENT — see the module header.
async def _bind(session: AsyncSession, principal: Principal) -> None:
    await set_user_context(session, principal.user_id)


_POSTING_COLUMNS = """
    id, status, flight_date, work_hours, at_night, operation_type, max_height_m,
    region, environment, required_slots, operated_by, description,
    published_at, closed_at, expires_on, created_at
"""


def _posting_out(row, applications: int | None = None) -> PostingOut:
    slots = list(row["required_slots"] or [])
    return PostingOut(
        **{k: row[k] for k in row if k != "required_slots"},
        required_slots=slots,
        required_labels=[slot_label(s) for s in slots],
        applications=applications,
    )


#: The two columns only the OFFERING studio's own list serves. They are added to
#: that one query rather than to `_POSTING_COLUMNS`, which is what keeps them off
#: the board and off the offer page by construction instead of by a filter.
#: How many published adverts the preview looks at before answering.
#:
#: The same ceiling the board's own `limit` accepts, and it is a ceiling rather
#: than a promise: past it the count is a FLOOR and `AlertMatches.scanned` says
#: so. A preview that silently stopped growing at 200 would read as «la bolsa se
#: ha quedado quieta», which is the failure a filter after a limit produces
#: (`board`'s own docstring, one screen up).
PREVIEW_SCAN_LIMIT = 200


#: The alert row plus the offer facts, read for the reader and never SERVED.
#:
#: `tenant_id` rides on this one query and on no other: it is compared against
#: the reader's own studio and dropped, because an advert of your own studio must
#: never reach your bell (`job_match`'s `own`). It is not in `_POSTING_COLUMNS`
#: and must not be — that is what keeps it off the board by construction.
_PREVIEW_COLUMNS = """
    id, status, flight_date, region, operation_type, at_night, tenant_id
"""


_OWNER_ONLY_COLUMNS = """
    source_shoot_id,
    (SELECT count(*) FROM job_applications a WHERE a.posting_id = p.id) AS n
"""


async def _states(session: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, set[str]]:
    """The events of a set of applications, folded into `state_of`'s input.

    One query for the whole page: a state per row read one at a time is how a
    list of twenty applications becomes twenty-one round trips.
    """
    if not ids:
        return {}
    rows = await session.execute(
        text(
            "SELECT application_id, kind FROM job_application_events "
            "WHERE application_id = ANY(:ids)"
        ),
        {"ids": ids},
    )
    out: dict[uuid.UUID, set[str]] = {i: set() for i in ids}
    for application_id, kind in rows:
        out[application_id].add(kind)
    return out


# ---------------------------------------------------------------------------
# The offering studio
# ---------------------------------------------------------------------------


@router.post("/anuncios", response_model=PostingOut, status_code=201)
async def create_posting(
    body: PostingIn, session: DbSession, principal: CurrentPrincipal
) -> PostingOut:
    """A DRAFT. Publishing is a second, deliberate act.

    The plan gate is checked HERE as well as at publication, and that is issue
    #65's rule rather than belt and braces: painting the whole publishing form
    for somebody who will collect a 402 at the end of it is the exact failure
    `/studio/normativa` had. The route that survives its own door is issue #157's
    lesson, so the door is on both.
    """
    await enforce_job_posting(session, principal.tenant_id, locale=principal.locale)
    await _bind(session, principal)

    slots = sorted({slot_key(parse_slot(s, locale=principal.locale)) for s in body.required_slots})
    row = (
        (
            await session.execute(
                text(f"""
            INSERT INTO job_postings (
                tenant_id, created_by, status, source_shoot_id, flight_date,
                work_hours, at_night, operation_type, max_height_m, region,
                environment, required_slots, operated_by, description, expires_on
            ) VALUES (
                :tenant, :author, 'draft', :shoot, :flight_date,
                :work_hours, :at_night, :operation_type, :max_height_m, :region,
                :environment, :slots, :operated_by, :description, :expires_on
            )
            RETURNING {_POSTING_COLUMNS}
            """),
                {
                    "tenant": principal.tenant_id,
                    "author": principal.user_id,
                    "shoot": body.source_shoot_id,
                    "flight_date": body.flight_date,
                    "work_hours": body.work_hours,
                    "at_night": body.at_night,
                    "operation_type": check_operation_type(
                        body.operation_type, locale=principal.locale
                    ),
                    "max_height_m": body.max_height_m,
                    "region": check_region(body.region, locale=principal.locale),
                    "environment": check_environment(body.environment, locale=principal.locale),
                    "slots": slots,
                    "operated_by": check_operated_by(
                        body.operated_by, locale=principal.locale
                    ).value,
                    "description": body.description,
                    "expires_on": body.expires_on,
                },
            )
        )
        .mappings()
        .one()
    )
    await session.commit()
    log.info("job_posting_drafted", posting=str(row["id"]), region=row["region"], slots=len(slots))
    return _posting_out(row)


@router.get("/anuncios", response_model=list[PostingOut])
async def list_own_postings(session: DbSession, principal: CurrentPrincipal) -> list[PostingOut]:
    """The studio's own, in every state. The `WHERE` is written even though the
    policy adds it: the policy is the backstop, not the excuse."""
    await _bind(session, principal)
    rows = (
        (
            await session.execute(
                text(f"""
                SELECT {_POSTING_COLUMNS}, {_OWNER_ONLY_COLUMNS}
                  FROM job_postings p
                 WHERE tenant_id = :tenant
                 ORDER BY created_at DESC
                """),
                {"tenant": principal.tenant_id},
            )
        )
        .mappings()
        .all()
    )
    return [_posting_out({k: r[k] for k in r if k != "n"}, int(r["n"])) for r in rows]


def _no_such_posting(locale: Locale) -> NoReturn:
    """The one 404 for a posting this studio's board cannot show."""
    raise JobBoardNotFound(
        refusal("job_board.no_such_posting", locale), code="job_board.no_such_posting"
    )


def _no_such_published_posting(locale: Locale) -> NoReturn:
    """The one 404 for a posting that is not published (or not there)."""
    raise JobBoardNotFound(
        refusal("job_board.no_such_published_posting", locale),
        code="job_board.no_such_published_posting",
    )


def _published_is_frozen(locale: Locale) -> NoReturn:
    """The one 409 for editing what is already published: it is closed and re-published."""
    raise JobBoardConflict(
        refusal("job_board.published_is_frozen", locale), code="job_board.published_is_frozen"
    )


def _no_such_application(locale: Locale) -> NoReturn:
    """The one 404 for an application the caller cannot act on."""
    raise JobBoardNotFound(
        refusal("job_board.no_such_application", locale), code="job_board.no_such_application"
    )


def _already_accepted(locale: Locale) -> NoReturn:
    """The one 409 for accepting an application twice (checked, and re-checked at the write)."""
    raise JobBoardConflict(
        refusal("job_board.already_accepted", locale), code="job_board.already_accepted"
    )


@router.patch("/anuncios/{posting_id}", response_model=PostingOut)
async def edit_draft(
    posting_id: uuid.UUID,
    body: PostingIn,
    session: DbSession,
    principal: CurrentPrincipal,
) -> PostingOut:
    """Correcting a DRAFT, and only a draft.

    It exists because without it a draft with a typo was a dead end: creating one
    is a screen with decisions and the only way to fix a wrong date was to close
    it and start again — the shape of alley this repository already paid for with
    a crew card that could not be corrected and could not be deleted (#211).
    Migration 0093 wrote `job_postings_edicion` for exactly this; what was
    missing was the route.

    **Published is 409 and not a partial edit**, with the sentence the domain
    serves. It is the other half of «publication by copy»: whoever applied did so
    against what this said, and changing it underneath leaves their application
    talking about another job. The rule is one and it is written once
    (`NO_EDITING_ONCE_PUBLISHED`), so the screen and the refusal say the same
    words.

    It takes the WHOLE body and not a patch of it despite the verb, and that is
    the trap of #211 read the other way round: a partial `PATCH` over a form that
    posts every field would need each absent key to mean «leave it», and the day
    a screen stops sending one it would silently keep a stale value. Sending the
    whole snapshot means what is on the form is what the draft says.
    """
    await enforce_job_posting(session, principal.tenant_id, locale=principal.locale)
    await _bind(session, principal)

    current = (
        (
            await session.execute(
                text("SELECT status FROM job_postings WHERE id = :id AND tenant_id = :tenant"),
                {"id": posting_id, "tenant": principal.tenant_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if current is None:
        _no_such_posting(principal.locale)
    if current["status"] != PostingStatus.DRAFT.value:
        _published_is_frozen(principal.locale)

    slots = sorted({slot_key(parse_slot(s, locale=principal.locale)) for s in body.required_slots})
    row = (
        (
            await session.execute(
                text(f"""
            UPDATE job_postings SET
                source_shoot_id = :shoot, flight_date = :flight_date,
                work_hours = :work_hours, at_night = :at_night,
                operation_type = :operation_type, max_height_m = :max_height_m,
                region = :region, environment = :environment,
                required_slots = :slots, operated_by = :operated_by,
                description = :description, expires_on = :expires_on,
                updated_at = now()
             WHERE id = :id AND tenant_id = :tenant AND status = 'draft'
            RETURNING {_POSTING_COLUMNS}
            """),
                {
                    "id": posting_id,
                    "tenant": principal.tenant_id,
                    "shoot": body.source_shoot_id,
                    "flight_date": body.flight_date,
                    "work_hours": body.work_hours,
                    "at_night": body.at_night,
                    "operation_type": check_operation_type(
                        body.operation_type, locale=principal.locale
                    ),
                    "max_height_m": body.max_height_m,
                    "region": check_region(body.region, locale=principal.locale),
                    "environment": check_environment(body.environment, locale=principal.locale),
                    "slots": slots,
                    "operated_by": check_operated_by(
                        body.operated_by, locale=principal.locale
                    ).value,
                    "description": body.description,
                    "expires_on": body.expires_on,
                },
            )
        )
        .mappings()
        .one()
    )
    await session.commit()
    log.info("job_posting_edited", posting=str(posting_id), slots=len(slots))
    return _posting_out(row)


@router.post("/anuncios/{posting_id}/publicacion", response_model=PostingOut)
async def publish_posting(
    posting_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> PostingOut:
    """Draft → published. Writes the expiry, which is what the sweep reads.

    Only from `draft`: republishing a closed posting would make the applications
    already sent answer a second call for a job somebody else may already have.
    """
    await enforce_job_posting(session, principal.tenant_id, locale=principal.locale)
    await _bind(session, principal)

    current = (
        (
            await session.execute(
                text(
                    "SELECT status, flight_date, expires_on FROM job_postings "
                    "WHERE id = :id AND tenant_id = :tenant"
                ),
                {"id": posting_id, "tenant": principal.tenant_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if current is None:
        _no_such_posting(principal.locale)
    if current["status"] != PostingStatus.DRAFT.value:
        _published_is_frozen(principal.locale)

    today = date.today()
    expiry = expiry_for(current["flight_date"], today, current["expires_on"])
    row = (
        (
            await session.execute(
                text(f"""
            UPDATE job_postings
               SET status = 'published', published_at = now(), expires_on = :expiry,
                   updated_at = now()
             WHERE id = :id AND tenant_id = :tenant AND status = 'draft'
            RETURNING {_POSTING_COLUMNS}
            """),
                {"id": posting_id, "tenant": principal.tenant_id, "expiry": expiry},
            )
        )
        .mappings()
        .one()
    )
    await session.commit()
    log.info("job_posting_published", posting=str(posting_id), expires_on=str(expiry))
    return _posting_out(row)


@router.post("/anuncios/{posting_id}/cierre", response_model=PostingOut)
async def close_posting(
    posting_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> PostingOut:
    """Closing, which is the only way a posting ever ends.

    There is no `DELETE` and there will not be one: it is what keeps the
    applications already sent meaning something, and what gives the retention
    deadline something to hang off.
    """
    await _bind(session, principal)
    row = (
        (
            await session.execute(
                text(f"""
            UPDATE job_postings
               SET status = 'closed', closed_at = now(), updated_at = now()
             WHERE id = :id AND tenant_id = :tenant
               AND status IN ('draft', 'published')
            RETURNING {_POSTING_COLUMNS}
            """),
                {"id": posting_id, "tenant": principal.tenant_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise JobBoardNotFound(
            refusal("job_board.no_such_open_posting", principal.locale),
            code="job_board.no_such_open_posting",
        )
    await session.commit()
    log.info("job_posting_closed", posting=str(posting_id))
    return _posting_out(row)


# ---------------------------------------------------------------------------
# The board, for candidates
# ---------------------------------------------------------------------------


@router.get("/tablon", response_model=list[PostingOut])
async def board(
    session: DbSession,
    principal: CurrentPrincipal,
    region: str | None = Query(default=None),
    operation_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[PostingOut]:
    """What is published, to anybody with a session.

    The session requirement lives in the POLICY and not here, which is what stops
    a future route from serving the board without one. The two filters narrow and
    never widen: there is nothing to widen to.

    **They are applied HERE and not by the screen**, and that is not a matter of
    taste: the `LIMIT` is applied by this query, so a filter that ran afterwards
    would ask for fifty rows, show the three that match and hide the rest with
    nothing on the page saying so. A filter after a limit is a filter that lies
    about what there is.

    Both refuse a value they do not know rather than returning nothing for it: an
    unknown region or an unknown operation type is a 422 that names it, never an
    empty board that reads as «no hay ofertas».
    """
    await _bind(session, principal)
    rows = (
        (
            await session.execute(
                text(f"""
                SELECT {_POSTING_COLUMNS} FROM job_postings
                 WHERE status = 'published'
                   AND (CAST(:region AS text) IS NULL OR region = :region)
                   AND (CAST(:operation_type AS text) IS NULL
                        OR operation_type = :operation_type)
                 ORDER BY flight_date ASC, created_at DESC
                 LIMIT :limit
                """),
                {
                    "region": check_region(region, locale=principal.locale) if region else None,
                    # `check_operation_type` takes `None` for «a posting need not
                    # say», so the empty string of a `<select>` with nothing
                    # chosen is folded to it before asking.
                    "operation_type": check_operation_type(
                        operation_type or None, locale=principal.locale
                    ),
                    "limit": limit,
                },
            )
        )
        .mappings()
        .all()
    )
    return [_posting_out(r) for r in rows]


@router.get("/tablon/{posting_id}", response_model=PostingOut)
async def board_detail(
    posting_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> PostingOut:
    await _bind(session, principal)
    row = (
        (
            await session.execute(
                text(f"SELECT {_POSTING_COLUMNS} FROM job_postings WHERE id = :id"),
                {"id": posting_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        _no_such_posting(principal.locale)
    return _posting_out(row)


async def _build_projection(
    session: AsyncSession, principal: Principal, posting, locale: Locale
) -> Projection:
    """The snapshot, built from the CANDIDATE'S OWN tenant and nobody else's.

    **The `locale` is an argument and never `principal.locale` read in here**,
    because this function has two callers that want two different answers: the
    preview writes in the READER's language, and applying freezes in the DEFAULT
    one. Reading the principal here would weld the row's language to whoever
    happened to press the button.

    This is the whole architecture of the issue in one function: nothing here
    reads across a frontier. The candidate is a tenant of their own — every
    account gets an organisation at signup — so their documents and their pilot
    block are read under their own context, with the ordinary policies. **No
    definer reaches anybody's `documents`, and if one ever has to, publication by
    copy has not been done.**
    """
    prefs = (
        (
            await session.execute(
                text(
                    "SELECT share_credentials, share_declared_hours, declared_hours "
                    "FROM job_candidate_prefs WHERE user_id = :u"
                ),
                {"u": principal.user_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    shares_credentials = bool(prefs and prefs["share_credentials"])
    shares_hours = bool(prefs and prefs["share_declared_hours"])

    who = (
        (
            await session.execute(
                text(
                    "SELECT pil_first_name, pil_first_surname, pil_second_surname "
                    "FROM tenant_settings WHERE tenant_id = :t"
                ),
                {"t": principal.tenant_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    # Three fields and not one, because the Ministry's form has three
    # (`nombreRazonPil`, `apellido1Pil`, `apellido2Pil`) and putting everything
    # in the first fills the paperwork in wrong — measured and written in
    # `ShootCrewOut`.
    display_name = " ".join(
        part
        for part in (
            (who or {}).get("pil_first_name"),
            (who or {}).get("pil_first_surname"),
            (who or {}).get("pil_second_surname"),
        )
        if part
    ).strip()

    credentials: list[ProjectionSlot] = []
    asked = list(posting["required_slots"] or [])
    if shares_credentials and asked:
        pairs = [parse_slot(s, locale=locale) for s in asked]
        rows = (
            (
                await session.execute(
                    text("""
                    SELECT category, kind, expires_on, confirmed, ocr_status
                      FROM documents
                     WHERE tenant_id = :t
                       AND (category, kind) IN (
                           SELECT * FROM unnest(
                               CAST(:categories AS text[]), CAST(:kinds AS text[])
                           )
                       )
                     ORDER BY confirmed DESC, expires_on DESC NULLS LAST
                    """),
                    {
                        "t": principal.tenant_id,
                        "categories": [c for c, _ in pairs],
                        "kinds": [k for _, k in pairs],
                    },
                )
            )
            .mappings()
            .all()
        )
        best: dict[str, dict] = {}
        for row in rows:
            best.setdefault(slot_key((row["category"], row["kind"])), dict(row))
        for key in asked:
            found = best.get(key)
            provenance = provenance_of(found["confirmed"], found["ocr_status"]) if found else None
            credentials.append(
                ProjectionSlot(
                    slot=key,
                    label=slot_label(key, locale),
                    present=found is not None,
                    expires_on=found["expires_on"] if found else None,
                    provenance=provenance.value if provenance else None,
                    sentence=credential_sentence(
                        key, found["expires_on"] if found else None, provenance, locale
                    ),
                )
            )

    hours = (
        declared_hours_text(prefs["declared_hours"], locale=locale)
        if shares_hours and prefs
        else None
    )
    return Projection(
        display_name=display_name,
        credentials=credentials,
        declared_hours=hours,
        consent_text=consent_sentence(
            studio="el estudio que publica",
            shares_credentials=shares_credentials,
            shares_hours=shares_hours,
        ),
    )


@router.get("/tablon/{posting_id}/proyeccion", response_model=Projection)
async def projection_preview(
    posting_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> Projection:
    """What sending would copy, and the sentence that goes under the button.

    Served rather than written into a screen so it is byte for byte what gets
    stored — the discipline of the waitlist's consent text and of
    `TokensPage.idle_days`.
    """
    await _bind(session, principal)
    posting = (
        (
            await session.execute(
                text(
                    "SELECT required_slots FROM job_postings WHERE id = :id AND status = 'published'"
                ),
                {"id": posting_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if posting is None:
        _no_such_published_posting(principal.locale)
    return await _build_projection(session, principal, posting, principal.locale)


@router.post("/tablon/{posting_id}/postulacion", response_model=ApplicationOut, status_code=201)
async def apply(
    posting_id: uuid.UUID,
    body: ApplicationIn,
    session: DbSession,
    principal: CurrentPrincipal,
) -> ApplicationOut:
    """Applying, which is the act that FREEZES the projection.

    A snapshot and not a live profile, and the four reasons are in §2.5 of the
    dossier. The one that decides: withdrawing consent must not empty what was
    already sent — with a live profile, deleting the projection would leave the
    applications already out there showing somebody who «no aporta nada», which
    is worse than withdrawing them.

    **Applying is free on all four plans**, including Gratis. There is no gate
    here and its absence is the thesis of the community, not an oversight.
    """
    await _bind(session, principal)
    posting = (
        (
            await session.execute(
                text(
                    # The public facts travel by NAME and never `SELECT *`: what
                    # gets frozen is the list `POSTING_PUBLIC_FACTS` names, so a
                    # column added to this table tomorrow does not walk into a
                    # snapshot because somebody widened a star.
                    "SELECT id, tenant_id, "
                    + ", ".join(POSTING_PUBLIC_FACTS)
                    + " FROM job_postings WHERE id = :id AND status = 'published'"
                ),
                {"id": posting_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if posting is None:
        _no_such_published_posting(principal.locale)
    if posting["tenant_id"] == principal.tenant_id:
        raise JobBoardConflict(
            refusal("job_board.own_posting", principal.locale), code="job_board.own_posting"
        )

    # **The freeze is written in the DEFAULT language and the reader's one is
    # composed when serving.** The row is the record: keeping it in one language
    # is what makes «lo guardado no se reclasifica» (0066) checkable at all, and
    # what keeps the Spanish this feature has always stored byte for byte where
    # it was. The words a person reads are `_application_out`'s job.
    projection = await _build_projection(session, principal, posting, DEFAULT_LOCALE)
    facts = posting_facts(posting)
    try:
        row = (
            (
                await session.execute(
                    text("""
                INSERT INTO job_applications
                    (posting_id, tenant_id, created_by, message, profile, posting_facts,
                     consent_text)
                VALUES (:posting, :tenant, :author, :message, CAST(:profile AS jsonb),
                        CAST(:facts AS jsonb), :consent)
                RETURNING id, posting_id, created_at, message, profile, posting_facts
                """),
                    {
                        "posting": posting_id,
                        "tenant": posting["tenant_id"],
                        "author": principal.user_id,
                        "message": body.message,
                        "profile": projection.model_dump_json(exclude={"consent_text"}),
                        # `json.dumps` and an explicit cast, because asyncpg does
                        # not serialise a `dict` for a `text()` parameter — only
                        # the ORM does. The trap 0126 measured, and the five other
                        # hand-written JSONB writes in this repository do the same.
                        "facts": json.dumps(facts, ensure_ascii=False),
                        "consent": projection.consent_text,
                    },
                )
            )
            .mappings()
            .one()
        )
    except IntegrityError:
        # The unique index, translated. A previous query would not be atomic —
        # two tabs cross it and the index decides anyway — so the collision has
        # to be translated in any case (the lesson of #156).
        await session.rollback()
        raise JobBoardConflict(
            refusal("job_board.already_applied", principal.locale),
            code="job_board.already_applied",
        ) from None
    await session.commit()
    log.info("job_application_sent", posting=str(posting_id), application=str(row["id"]))
    return _application_out({**row, "revealed": None, "purged": False}, set(), principal.locale)


# ---------------------------------------------------------------------------
# The two sides of an application
# ---------------------------------------------------------------------------

_APPLICATION_COLUMNS = "a.id, a.posting_id, a.created_at, a.message, a.profile, a.posting_facts"

_REVEAL = """
    (SELECT e.revealed FROM job_application_events e
      WHERE e.application_id = a.id AND e.kind = 'accepted') AS revealed,
    (SELECT e.revealed_purged_at IS NOT NULL FROM job_application_events e
      WHERE e.application_id = a.id AND e.kind = 'accepted') AS purged
"""


def _profile_in(profile: dict, locale: Locale) -> dict:
    """The frozen snapshot with its sentences written again in ONE language.

    **The facts are frozen and the WORDS are not**, which is the same split
    `expiry_sentence` made for the expiry notice: the nightly job writes the row
    in the default language and the mail writes it again in the reader's. Here
    the row is what the candidate sent that day — the slot, whether there is a
    file, its date and where that date came from — and those four are what
    `credential_sentence` needs. Nothing is re-read from anybody's `documents`:
    changing a document after applying still does not change what was sent, which
    is the whole point of freezing.

    A slot whose facts are not all there falls back to the stored sentence rather
    than composing a worse one — that is a row written before this existed, or by
    something that is not this route, and rule 0066 says what is stored is not
    reclassified.
    """
    slots = profile.get("credentials")
    if not isinstance(slots, list):
        return profile
    rewritten = []
    for slot in slots:
        key = slot.get("slot") if isinstance(slot, dict) else None
        if not key:
            rewritten.append(slot)
            continue
        raw = slot.get("provenance")
        try:
            provenance = Provenance(raw) if raw else None
        except ValueError:
            # A provenance this build does not know. Keep the stored words: they
            # are the ones that were true, and inventing a sentence around a
            # value we cannot read would be worse than an older language.
            rewritten.append(slot)
            continue
        expires = slot.get("expires_on")
        rewritten.append(
            {
                **slot,
                "label": slot_label(key, locale),
                "sentence": credential_sentence(
                    key, date.fromisoformat(expires) if expires else None, provenance, locale
                ),
            }
        )
    return {**profile, "credentials": rewritten}


def _application_out(row, kinds: set[str], locale: Locale) -> ApplicationOut:
    return ApplicationOut(
        id=row["id"],
        posting_id=row["posting_id"],
        state=state_of(kinds).value,
        created_at=row["created_at"],
        message=row["message"],
        profile=_profile_in(row["profile"] or {}, locale),
        posting_facts=row["posting_facts"],
        revealed=row["revealed"] or {},
        reveal_purged=bool(row["purged"]),
    )


@router.get("/postulaciones", response_model=list[ApplicationOut])
async def my_applications(session: DbSession, principal: CurrentPrincipal) -> list[ApplicationOut]:
    """Mine, by AUTHOR. `WHERE tenant_id = <mine>` here answers ZERO rows.

    That column is the tenant of the POSTING (see 0093's header), so the filter
    somebody would write out of habit is the one that silently returns nothing.
    """
    await _bind(session, principal)
    rows = (
        (
            await session.execute(
                text(f"""
                SELECT {_APPLICATION_COLUMNS}, {_REVEAL}
                  FROM job_applications a
                 WHERE a.created_by = :author
                 ORDER BY a.created_at DESC
                """),
                {"author": principal.user_id},
            )
        )
        .mappings()
        .all()
    )
    states = await _states(session, [r["id"] for r in rows])
    return [_application_out(r, states.get(r["id"], set()), principal.locale) for r in rows]


@router.get("/anuncios/{posting_id}/postulaciones", response_model=list[ApplicationOut])
async def applications_for_posting(
    posting_id: uuid.UUID,
    session: DbSession,
    principal: CurrentPrincipal,
    withdrawn: bool = Query(default=False),
) -> list[ApplicationOut]:
    """The offerer's side. Reading does NOT mark anything as seen.

    «Visto» is an act the offerer performs, so it is a `POST`. A `GET` that
    writes would let a link scanner tell a candidate their application was read.

    **Whoever withdraws drops out of this list**, which is the working list of
    who is still available. `?withdrawn=true` brings them back with their state,
    and the thirty-day retention deadline exists precisely so that call has
    something to answer: the offerer must be able to find out why somebody is no
    longer there, which is not the same as having them in the way.
    """
    await _bind(session, principal)
    rows = (
        (
            await session.execute(
                text(f"""
                SELECT {_APPLICATION_COLUMNS}, {_REVEAL}
                  FROM job_applications a
                 WHERE a.posting_id = :posting AND a.tenant_id = :tenant
                   AND (:withdrawn OR NOT EXISTS (
                        SELECT 1 FROM job_application_events e
                         WHERE e.application_id = a.id AND e.kind = 'withdrawn'))
                 ORDER BY a.created_at ASC
                """),
                {
                    "posting": posting_id,
                    "tenant": principal.tenant_id,
                    "withdrawn": withdrawn,
                },
            )
        )
        .mappings()
        .all()
    )
    states = await _states(session, [r["id"] for r in rows])
    return [_application_out(r, states.get(r["id"], set()), principal.locale) for r in rows]


async def _event(
    session: AsyncSession,
    principal: Principal,
    application_id: uuid.UUID,
    kind: EventKind,
) -> ApplicationOut:
    """Write one ordinary event and give back the application's new state.

    Which side may write which `kind` is decided by the POLICY — the `WITH CHECK`
    of 0093 pairs the two — and the check below is the COURTESY half. Without it
    a candidate pressing «rechazar» collects the policy's own refusal, which is a
    500 with RLS vocabulary in it; with it, they get a 403 and a sentence.

    **403 and not 404 here**, which is the exception #197 wrote down: the
    application IS on the reader's screen, so «no existe» would deny them
    something they are looking at. What they cannot see is still a 404, and that
    is the `one_or_none()` above.

    `ON CONFLICT DO NOTHING` against the one-per-kind index makes repeating
    idempotent rather than a 409: repeating is not an offence.
    """
    row = (
        (
            await session.execute(
                text(f"""
            SELECT {_APPLICATION_COLUMNS}, a.tenant_id, a.created_by, {_REVEAL}
              FROM job_applications a WHERE a.id = :id
            """),
                {"id": application_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        _no_such_application(principal.locale)

    if kind in OFFERER_EVENTS and row["tenant_id"] != principal.tenant_id:
        raise JobBoardForbidden(
            refusal("job_board.application_of_another_studio", principal.locale),
            code="job_board.application_of_another_studio",
        )
    if kind in CANDIDATE_EVENTS and row["created_by"] != principal.user_id:
        raise JobBoardForbidden(
            refusal("job_board.only_the_applicant_withdraws", principal.locale),
            code="job_board.only_the_applicant_withdraws",
        )

    kinds = (await _states(session, [application_id])).get(application_id, set())
    if state_of(kinds) is ApplicationState.WITHDRAWN and kind is not EventKind.WITHDRAWN:
        raise JobBoardConflict(
            refusal("job_board.applicant_withdrew", principal.locale),
            code="job_board.applicant_withdrew",
        )

    await session.execute(
        text("""
        INSERT INTO job_application_events (application_id, tenant_id, kind, actor)
        VALUES (:id, :tenant, :kind, :actor)
        ON CONFLICT (application_id, kind) DO NOTHING
        """),
        {
            "id": application_id,
            "tenant": row["tenant_id"],
            "kind": kind.value,
            "actor": principal.user_id,
        },
    )
    await session.commit()
    log.info("job_application_event", application=str(application_id), kind=kind.value)
    return _application_out(row, kinds | {kind.value}, principal.locale)


@router.post("/postulaciones/{application_id}/vista", response_model=ApplicationOut)
async def mark_seen(
    application_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> ApplicationOut:
    await _bind(session, principal)
    return await _event(session, principal, application_id, EventKind.SEEN)


@router.post("/postulaciones/{application_id}/rechazo", response_model=ApplicationOut)
async def reject(
    application_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> ApplicationOut:
    """Rejecting, with NO compulsory reason.

    A compulsory reason gets filled in with «no encaja» and reads worse than
    silence — so there is no field for one, rather than an optional field nobody
    fills in.
    """
    await _bind(session, principal)
    return await _event(session, principal, application_id, EventKind.REJECTED)


@router.post("/postulaciones/{application_id}/retirada", response_model=ApplicationOut)
async def withdraw(
    application_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> ApplicationOut:
    """Withdrawing, and it can be done from ACCEPTED.

    A pilot who can no longer go has to be able to say so and the state has to
    show it. What it does not undo is a reveal that already happened, and that is
    said on ACCEPTING — `GET /aviso-de-aceptacion` — which is when it is useful.
    """
    await _bind(session, principal)
    return await _event(session, principal, application_id, EventKind.WITHDRAWN)


@router.get("/aviso-de-aceptacion", response_model=Notice)
async def acceptance_notice(principal: CurrentPrincipal) -> Notice:
    """The sentence the offerer's screen prints before the irreversible button.

    Served rather than written into the screen for the same reason as the consent
    sentence: what is shown and what the decision says have to be the same bytes.

    It takes a principal even though it reads nothing, and that is not ceremony:
    a route with no principal sets no RLS context, so a sibling added under it
    tomorrow would answer zero rows in silence — which is why
    `test_gates_by_role.py` refuses one outside `/public/`. This copy is studio
    copy and there is no reason for it to be readable without a session.
    """
    del principal
    return Notice(notice=REVEAL_IS_NOT_REVERSIBLE)


@router.post("/postulaciones/{application_id}/aceptacion", response_model=ApplicationOut)
async def accept(
    application_id: uuid.UUID,
    body: RevealIn,
    session: DbSession,
    principal: CurrentPrincipal,
) -> ApplicationOut:
    """Accepting: the one act that crosses the frontier, so the one definer.

    In the same transaction it writes the `accepted` event with the reveal plus
    the candidate's e-mail — read INSIDE the function, so there is no projection
    a refactor can forget — and marks the posting as `filled`.

    **What it does NOT do: anything to the shoot.** Accepting a pilot does not
    assign them, does not create a `crew_members` row and does not touch
    `shoot_crew`. Creating a crew card means putting a third party's personal
    data into the offerer's tenant, and that is an act a person performs with the
    data in front of them, never a side effect. The next button, yes; automatic,
    no.
    """
    await _bind(session, principal)
    row = (
        (
            await session.execute(
                text(f"""
            SELECT {_APPLICATION_COLUMNS}, a.tenant_id, {_REVEAL}
              FROM job_applications a
             WHERE a.id = :id AND a.tenant_id = :tenant
            """),
                {"id": application_id, "tenant": principal.tenant_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        _no_such_application(principal.locale)

    kinds = (await _states(session, [application_id])).get(application_id, set())
    state = state_of(kinds)
    if state in {ApplicationState.WITHDRAWN, ApplicationState.REJECTED}:
        raise JobBoardConflict(
            refusal("job_board.application_not_alive", principal.locale),
            code="job_board.application_not_alive",
        )
    if state is ApplicationState.ACCEPTED:
        _already_accepted(principal.locale)

    written = (
        await session.execute(
            text("SELECT app_job_application_accept(:id, CAST(:revealed AS jsonb))"),
            {"id": application_id, "revealed": body.model_dump_json(exclude_none=True)},
        )
    ).scalar_one()
    if not written:
        # The pattern of `app_apply_subscription`: a write that hit nothing is
        # LOGGED rather than answered with a 200. Reaching this line means the
        # index refused a second acceptance between the check above and here.
        await session.rollback()
        log.error("job_board_accept_no_effect", application=str(application_id))
        _already_accepted(principal.locale)

    await session.execute(
        text("""
        UPDATE job_postings SET status = 'filled', closed_at = now(), updated_at = now()
         WHERE id = :posting AND tenant_id = :tenant AND status = 'published'
        """),
        {"posting": row["posting_id"], "tenant": principal.tenant_id},
    )

    # Read back BEFORE committing, and that order is not tidiness.
    #
    # Both contexts are `SET LOCAL` — `auth.py::set_tenant_context` and
    # `set_user_context` both pass `is_local => true` — so a `COMMIT` ends the
    # transaction and takes them with it. A query after the commit runs with NO
    # tenant and NO author, which under these policies is not an error: it is
    # ZERO ROWS. Measured here as `NoResultFound`, i.e. a 500 on the reply of an
    # acceptance that had already been written. It is the fail-closed rule doing
    # its job in the one place where it looks like a bug.
    fresh = (
        (
            await session.execute(
                text(f"""
            SELECT {_APPLICATION_COLUMNS}, {_REVEAL}
              FROM job_applications a WHERE a.id = :id
            """),
                {"id": application_id},
            )
        )
        .mappings()
        .one()
    )
    await session.commit()
    # Neither the reveal nor the message is logged: they are request bodies, and
    # this one carries a pin and two people's contact details.
    log.info("job_application_accepted", application=str(application_id))
    return _application_out(fresh, kinds | {EventKind.ACCEPTED.value}, principal.locale)


# ---------------------------------------------------------------------------
# The candidate's opt-in preferences
# ---------------------------------------------------------------------------


@router.get("/preferencias", response_model=Preferences)
async def read_preferences(session: DbSession, principal: CurrentPrincipal) -> Preferences:
    """No row is the same answer as a row with everything off. Born switched off."""
    await _bind(session, principal)
    row = (
        (
            await session.execute(
                text(
                    "SELECT share_credentials, share_declared_hours, declared_hours "
                    "FROM job_candidate_prefs WHERE user_id = :u"
                ),
                {"u": principal.user_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    return Preferences(**row) if row else Preferences()


@router.put("/preferencias", response_model=Preferences)
async def write_preferences(
    body: Preferences, session: DbSession, principal: CurrentPrincipal
) -> Preferences:
    """What of themselves an application may carry. Of the PERSON, not the studio.

    Whoever belongs to two studios has one answer, not one per studio — the
    argument that left `user_survey` without a `tenant_id` (#177).

    Changing this does NOT change anything already sent: applications carry a
    frozen snapshot. Switching a flag off stops the NEXT application from
    carrying it; the ones already out there are withdrawn, not edited.
    """
    # `declared_hours_text` is the vocabulary door and it raises `InvalidJobBoard`,
    # i.e. a keyed 422 naming the field — never a `ValueError`, which would be a 500
    # on a form somebody just filled in.
    declared_hours_text(body.declared_hours, locale=principal.locale)
    if body.share_declared_hours and body.declared_hours is None:
        raise InvalidJobBoard(
            refusal("job_board.hours_shared_without_a_band", principal.locale),
            code="job_board.hours_shared_without_a_band",
        )

    await _bind(session, principal)
    row = (
        (
            await session.execute(
                text("""
            INSERT INTO job_candidate_prefs
                (user_id, share_credentials, share_declared_hours, declared_hours)
            VALUES (:u, :credentials, :hours, :band)
            ON CONFLICT (user_id) DO UPDATE SET
                share_credentials = EXCLUDED.share_credentials,
                share_declared_hours = EXCLUDED.share_declared_hours,
                declared_hours = EXCLUDED.declared_hours,
                updated_at = now()
            RETURNING share_credentials, share_declared_hours, declared_hours
            """),
                {
                    "u": principal.user_id,
                    "credentials": body.share_credentials,
                    "hours": body.share_declared_hours,
                    "band": body.declared_hours,
                },
            )
        )
        .mappings()
        .one()
    )
    await session.commit()
    return Preferences(**row)


@router.get("/alertas", response_model=AlertPrefs)
async def read_alerts(session: DbSession, principal: CurrentPrincipal) -> AlertPrefs:
    """A pilot's job-board alert. No row is the same answer as everything off.

    Of the PERSON and not the studio (#177): whoever belongs to two studios has
    one set of criteria, not one per studio. The read is bound to `app.user_id`
    like everything on this board — forgetting `set_user_context` returns zero
    rows and no error (module header).
    """
    await _bind(session, principal)
    row = (
        (
            await session.execute(
                text(
                    "SELECT active, email_channel, regions, operation_types, "
                    "include_night, min_notice_days FROM job_alerts WHERE user_id = :u"
                ),
                {"u": principal.user_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        return AlertPrefs()
    return AlertPrefs(
        active=row["active"],
        email_channel=row["email_channel"],
        regions=list(row["regions"] or []),
        operation_types=list(row["operation_types"] or []),
        include_night=row["include_night"],
        min_notice_days=row["min_notice_days"],
    )


@router.put("/alertas", response_model=AlertPrefs)
async def write_alerts(
    body: AlertPrefs, session: DbSession, principal: CurrentPrincipal
) -> AlertPrefs:
    """Declare or update the alert. The worker's daily sweep reads it from here.

    The criteria are validated against the board's own vocabulary and refused
    with a 422 that names the value — never a 500 with `CHECK` vocabulary in it
    (the courtesy half of the door). Turning `active` off is how a pilot stops
    the alert; there is no delete on the screen, and none is needed.
    """
    regions = check_alert_regions(body.regions, locale=principal.locale)
    operation_types = check_alert_operation_types(body.operation_types, locale=principal.locale)
    min_notice_days = check_min_notice_days(body.min_notice_days, locale=principal.locale)

    await _bind(session, principal)
    row = (
        (
            await session.execute(
                text("""
            INSERT INTO job_alerts
                (user_id, active, email_channel, regions, operation_types,
                 include_night, min_notice_days)
            VALUES (:u, :active, :email, :regions, :types, :night, :notice)
            ON CONFLICT (user_id) DO UPDATE SET
                active = EXCLUDED.active,
                email_channel = EXCLUDED.email_channel,
                regions = EXCLUDED.regions,
                operation_types = EXCLUDED.operation_types,
                include_night = EXCLUDED.include_night,
                min_notice_days = EXCLUDED.min_notice_days,
                updated_at = now()
            RETURNING active, email_channel, regions, operation_types,
                      include_night, min_notice_days
            """),
                {
                    "u": principal.user_id,
                    "active": body.active,
                    "email": body.email_channel,
                    "regions": regions,
                    "types": operation_types,
                    "night": body.include_night,
                    "notice": min_notice_days,
                },
            )
        )
        .mappings()
        .one()
    )
    await session.commit()
    return AlertPrefs(
        active=row["active"],
        email_channel=row["email_channel"],
        regions=list(row["regions"] or []),
        operation_types=list(row["operation_types"] or []),
        include_night=row["include_night"],
        min_notice_days=row["min_notice_days"],
    )


async def _alert_criteria(session: AsyncSession, principal: Principal) -> AlertCriteria:
    """This person's saved criteria, or the row 0101 would create for them.

    No row is the same answer as a row with everything off — the shape
    `read_alerts` already serves — and `AlertCriteria` is born switched off for
    the same reason: forgetting leaves somebody OUT of an alert rather than in
    one, which is the only direction that cannot hurt.
    """
    row = (
        (
            await session.execute(
                text(
                    "SELECT active, regions, operation_types, include_night, "
                    "min_notice_days FROM job_alerts WHERE user_id = :u"
                ),
                {"u": principal.user_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    return AlertCriteria.from_row(row)


@router.get("/alertas/coincidencias", response_model=AlertMatches)
async def alert_matches(session: DbSession, principal: CurrentPrincipal) -> AlertMatches:
    """«Con estos criterios hay N oportunidades abiertas» (#231, F3).

    The cross runs in PYTHON here and in SQL in the sweep, and that is a decision
    with its reasoning in `aerset_domain/job_match.py`: the screen needs the
    REASON as well as the verdict, and a round trip per advert to learn it is
    worse than one scan of a board this size. The two are crossed by
    `test_the_sql_and_the_pure_reader_agree`.

    It answers even with the alert switched OFF, and that is the point: whoever
    is about to turn it on is exactly who needs to know whether it will bring
    them one offer or forty. `active` travels beside the count so the screen can
    tell «encajan» from «te llegan».
    """
    await _bind(session, principal)
    criteria = await _alert_criteria(session, principal)
    rows = (
        (
            await session.execute(
                text(f"""
                SELECT {_PREVIEW_COLUMNS} FROM job_postings
                 WHERE status = 'published'
                 ORDER BY flight_date ASC, created_at DESC
                 LIMIT :limit
                """),
                {"limit": PREVIEW_SCAN_LIMIT},
            )
        )
        .mappings()
        .all()
    )
    matched = matching_offers(
        # **The CRITERIA, with the switch forced on**, and that is the whole
        # sentence the screen prints: «con estos criterios hay N oportunidades
        # abiertas». Evaluated as saved it would answer ZERO to everybody whose
        # alert is off — which is everybody who has not opted in yet, i.e.
        # precisely the person the preview exists for, and a zero there reads as
        # «no hay trabajo». `active` travels separately so the screen can say
        # «encajan» and «pero están apagadas» as the two facts they are.
        replace(criteria, active=True),
        [OfferFacts.from_row(r) for r in rows],
        today=date.today(),
        own_tenants=(principal.tenant_id,),
    )
    # The cards are read back through the ORDINARY board columns, so `tenant_id`
    # cannot ride out with them even by accident: `_PREVIEW_COLUMNS` never
    # reaches a response model.
    ids = [uuid.UUID(m.posting_id) for m in matched[:12]]
    postings: list[PostingOut] = []
    if ids:
        cards = (
            (
                await session.execute(
                    text(
                        f"SELECT {_POSTING_COLUMNS} FROM job_postings "
                        "WHERE id = ANY(:ids) ORDER BY flight_date ASC"
                    ),
                    {"ids": ids},
                )
            )
            .mappings()
            .all()
        )
        postings = [_posting_out(c) for c in cards]
    return AlertMatches(
        active=criteria.active,
        count=len(matched),
        scanned=len(rows),
        limit=PREVIEW_SCAN_LIMIT,
        postings=postings,
    )


@router.get("/tablon/{posting_id}/aviso", response_model=AlertReason)
async def alert_reason(
    posting_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> AlertReason:
    """«Te avisamos de este anuncio porque…», composed for the READER.

    It is derived from the ACTUAL match and never from a query parameter, so it
    cannot be forged by editing an address and it is true however somebody
    arrived — from the bell, from the board or from a link a friend sent.

    404 for an advert that does not exist AND for one that is not visible, which
    is one answer on purpose: telling them apart turns this into an oracle for
    enumerating other studios' drafts (the module header).
    """
    await _bind(session, principal)
    row = (
        (
            await session.execute(
                text(f"SELECT {_PREVIEW_COLUMNS} FROM job_postings WHERE id = :id"),
                {"id": posting_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        _no_such_posting(principal.locale)
    criteria = await _alert_criteria(session, principal)
    verdict = match_offer(
        # The switch is forced on for the same reason `alert_matches` forces it:
        # what is being explained is the CRITERIA, and evaluated as saved this
        # would answer «no encaja» to everybody who has not opted in — the exact
        # reader who needs to be told «encaja, pero los tienes apagados». That
        # second sentence is what `active` below makes sayable.
        replace(criteria, active=True),
        OfferFacts.from_row(row),
        today=date.today(),
        own=row["tenant_id"] == principal.tenant_id,
    )
    return AlertReason(
        active=criteria.active,
        matched=verdict.matched,
        reasons=reason_sentences(verdict, principal.locale),
    )
