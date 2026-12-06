# SPDX-License-Identifier: AGPL-3.0-or-later
"""Support seen from the studio: opening a ticket and following the thread.

Here one ONLY writes as oneself and reads one's own. Answering and closing live
in the panel, with the owner role, and the database imposes it: the application
role has no UPDATE on `support_tickets` and cannot insert a message with
`sender = 'staff'` (migration 0054). This module exercises that frontier; the
database imposes it.

## A ticket is COMMUNITY data, not tenant data

Its RLS goes by `app.user_id` and not by `app.tenant_id`, which is the only thing
the tenancy middleware sets. Hence the `set_user_context` at the start of every
endpoint: without it the INSERT is refused by the policy —not by a privilege— and
the message («new row violates row-level security policy») looks nothing like the
cause, which is a context nobody set. And the reads do not fail: they return zero
rows, which is worse.

## The context is filled in on the SERVER

The plan comes from `tenant_settings` and the environment from the configuration;
the client only contributes the path the form was opened from. It is deliberate:
a plan that travels in the request body is a plan that can be written by hand,
and the inbox would stop serving what it serves —knowing what whoever writes
really ran into— the moment a single row lied.

## Who can (issue #186 audit)

**Any member, and only their own.** A ticket belongs to the PERSON who wrote it
and not to the organization (migration 0054): it carries no `tenant_id`, the
frontier is `app_current_user()`, and that is why an administrator does not read
their team's tickets. It is the same third class of data as the spots.

"""

import uuid
from datetime import datetime
from typing import NoReturn

import structlog
from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from aerset_api.auth import CurrentPrincipal
from aerset_api.community.context import set_user_context
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.refusals import SupportConflict, SupportNotFound
from aerset_api.tenancy import get_plan
from aerset_domain.errors import ValidationFailed
from aerset_domain.language import Locale
from aerset_domain.messages import refusal
from aerset_domain.support import InvalidTicket, clean_message, clean_ticket

router = APIRouter(prefix="/support", tags=["support"])
log = structlog.get_logger()


class TicketIn(BaseModel):
    subject: str
    kind: str
    body: str
    #: Where it was opened from. The only context the client contributes,
    #: because it is the only thing the server cannot know.
    path: str | None = None


class MessageIn(BaseModel):
    body: str


class MessageOut(BaseModel):
    id: uuid.UUID
    sender: str
    body: str
    created_at: datetime


class TicketOut(BaseModel):
    id: uuid.UUID
    subject: str
    kind: str
    status: str
    plan: str | None
    path: str | None
    created_at: datetime
    #: When the thread last moved, and whether we were the ones who moved it.
    #:
    #: Computed, never stored: keeping an `updated_at` would mean granting UPDATE
    #: on the table to the application role, which is the privilege 0054 removes
    #: on purpose. A derived datum computed where it is painted cannot drift from
    #: what it summarises.
    last_activity: datetime
    messages: int
    #: `true` when the thread's last message is ours: it is what makes the list
    #: readable at a glance («aquí te hemos contestado»).
    answered: bool


class TicketDetail(TicketOut):
    thread: list[MessageOut]


#: What the list and the detail need from the thread, in a single pass.
#:
#: `ORDER BY … , id` is NOT decoration: `now()` is the TRANSACTION's stamp, and
#: opening a ticket writes the row and its first message at once, so they tie to
#: the microsecond. With the tie unbroken, the order is decided by the query
#: plan. See CLAUDE.md — it already happened with `agent_messages`.
_SUMMARY = """
    SELECT t.id, t.subject, t.kind, t.status, t.plan, t.path, t.created_at,
           coalesce(max(m.created_at), t.created_at) AS last_activity,
           count(m.id) AS messages,
           coalesce(
               (SELECT x.sender = 'staff'
                  FROM support_messages x
                 WHERE x.ticket_id = t.id
                 ORDER BY x.created_at DESC, x.id DESC
                 LIMIT 1),
               false
           ) AS answered
      FROM support_tickets t
      LEFT JOIN support_messages m ON m.ticket_id = t.id
"""


@router.post("/tickets", response_model=TicketDetail, status_code=201)
async def open_ticket(
    session: DbSession, principal: CurrentPrincipal, body: TicketIn
) -> TicketDetail:
    """Open a ticket. The subject and the first message go in the same gesture.

    A ticket with no message would be an empty row in an inbox, and whoever
    opened it would believe they had told us something.
    """
    await set_user_context(session, principal.user_id)

    try:
        new_ticket = clean_ticket(body.model_dump(), locale=principal.locale)
    except InvalidTicket as e:
        raise ValidationFailed(str(e)) from None

    plan = await get_plan(session, principal.tenant_id)
    environment = get_settings().environment

    try:
        created = (
            (
                await session.execute(
                    text("""
                    INSERT INTO support_tickets
                        (user_id, subject, kind, plan, path, environment)
                    VALUES (:u, :subject, :kind, :plan, :path, :env)
                    RETURNING id, created_at
                    """),
                    {
                        "u": principal.user_id,
                        "subject": new_ticket.subject,
                        "kind": new_ticket.kind,
                        "plan": plan.value,
                        "path": new_ticket.path,
                        "env": environment,
                    },
                )
            )
            .mappings()
            .one()
        )
        await session.execute(
            text("""
            INSERT INTO support_messages (ticket_id, sender, body)
            VALUES (:t, 'user', :body)
            """),
            {"t": created["id"], "body": new_ticket.body},
        )
        await session.commit()
    except IntegrityError:
        await session.rollback()
        # The unique index on `status = 'new'`. A double submit is not an error
        # that has to be explained in database vocabulary.
        raise SupportConflict(
            refusal("support.already_open", principal.locale), code="support.already_open"
        ) from None

    log.info(
        "support_ticket_opened",
        ticket=str(created["id"]),
        kind=new_ticket.kind,
        plan=plan.value,
        path=new_ticket.path,
    )
    return await _detail(session, principal.user_id, created["id"], principal.locale)


@router.get("/tickets", response_model=list[TicketOut])
async def my_tickets(session: DbSession, principal: CurrentPrincipal) -> list[TicketOut]:
    """Mine, with their status and their last activity.

    The resolved ones are NOT hidden: the question one asks in front of this
    screen is usually «¿esto ya lo conté?», and a list that only shows what is
    open answers «no» to something that was told.
    """
    await set_user_context(session, principal.user_id)
    rows = (
        (
            await session.execute(
                text(f"""
                {_SUMMARY}
                 WHERE t.user_id = :u
                 GROUP BY t.id
                 ORDER BY last_activity DESC, t.id DESC
                """),
                {"u": principal.user_id},
            )
        )
        .mappings()
        .all()
    )
    return [TicketOut(**f) for f in rows]


@router.get("/tickets/{ticket_id}", response_model=TicketDetail)
async def read_ticket(
    session: DbSession, principal: CurrentPrincipal, ticket_id: uuid.UUID
) -> TicketDetail:
    await set_user_context(session, principal.user_id)
    return await _detail(session, principal.user_id, ticket_id, principal.locale)


@router.post("/tickets/{ticket_id}/messages", response_model=TicketDetail, status_code=201)
async def reply(
    session: DbSession, principal: CurrentPrincipal, ticket_id: uuid.UUID, body: MessageIn
) -> TicketDetail:
    """Add something to one's own thread.

    One can write on a resolved ticket too —«sigue pasando» is the most useful
    answer we can be given— and that does NOT reopen it: the status is moved by
    whoever answers, and the database prevents anybody else from moving it.
    """
    await set_user_context(session, principal.user_id)
    try:
        # NOT named `text`: that shadowed sqlalchemy.text and the very next
        # call raised TypeError — a customer replying to their own thread got
        # a 500. Third instance of the same shadowing, found 2026-08-20.
        message_body = clean_message(body.body, locale=principal.locale)
    except InvalidTicket as e:
        raise ValidationFailed(str(e)) from None

    escritos = (
        await session.execute(
            text("""
            INSERT INTO support_messages (ticket_id, sender, body)
            SELECT t.id, 'user', :body
              FROM support_tickets t
             WHERE t.id = :id AND t.user_id = :u
            """),
            {"id": ticket_id, "u": principal.user_id, "body": message_body},
        )
    ).rowcount
    if not escritos:
        # Zero rows means that thread does not exist OR that it is not theirs,
        # and both answers have to be the same one: telling them apart would turn
        # this endpoint into a way of finding out which identifiers exist.
        await session.rollback()
        _no_such_thread(principal.locale)

    await session.commit()
    log.info("support_message_added", ticket=str(ticket_id))
    return await _detail(session, principal.user_id, ticket_id, principal.locale)


def _no_such_thread(locale: Locale) -> NoReturn:
    """The one 404 for a thread that is not there OR not theirs (same answer on purpose)."""
    raise SupportNotFound(refusal("support.no_such_thread", locale), code="support.no_such_thread")


async def _detail(session, user_id: str, ticket_id, locale: Locale) -> TicketDetail:
    """The ticket with its thread, or a 404.

    It sets the context again because it can be called after a `commit`, which
    closes the transaction and with it the `SET LOCAL`. Without this line the
    detail returned after opening a ticket would come out empty — with no error,
    which is the form this failure always takes.
    """
    await set_user_context(session, user_id)
    row = (
        (
            await session.execute(
                text(f"""
                {_SUMMARY}
                 WHERE t.id = :id AND t.user_id = :u
                 GROUP BY t.id
                """),
                {"id": ticket_id, "u": user_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        _no_such_thread(locale)

    messages = (
        (
            await session.execute(
                text("""
                SELECT id, sender, body, created_at
                  FROM support_messages
                 WHERE ticket_id = :id
                 ORDER BY created_at, id
                """),
                {"id": ticket_id},
            )
        )
        .mappings()
        .all()
    )
    return TicketDetail(**row, thread=[MessageOut(**m) for m in messages])
